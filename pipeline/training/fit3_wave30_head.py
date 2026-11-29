"""Wave 30: Anchored head-only & low-rank linear residual correction on frozen `fit3-v14` / `fit3-v16` features.

Predeclared Protocol (registered BEFORE running any head-residual sweep or AutoEval):
  - Verified immutable base models:
      * `fit3-v14` (`f5d5e070...`): 84.11% bench acc, 0.8117 Macro-F1, 0.0408 ECE, 0 warnings, 9/12 FA.
      * `fit3-v16` (`99752075...`): 81.46% bench acc, 0.8051 Macro-F1, 0.0502 ECE, 0 warnings, 9/12 FA.
  - Strictly freezes `distilbert.*` and `pre_classifier.*` (`freeze_prefixes=("distilbert.", "pre_classifier.")`).
  - Extracts 768-dim post-ReLU features `H` + base logits `Z_base` once per base onto
    `.local/fit3_experiments/fit3_v30_head_features.pt`, keeping dev/cal/held completely leak-isolated.
  - Fits bias-only (`db`), low-rank residual (`A @ B + db`, `rank in {4, 8, 16}`), or strongly shrunk
    linear residual (`dW + db`) merged back into canonical 46-label `Linear(768, 46)` (`classifier.*`),
    with KL + L2 shrinkage to `Z_base` on matched non-target replay + negative/unsupported ceilings.
  - Selects strictly on grouped dev (`dom_dev`, `dom_dev_noisy`, `bit_dev`, `neg_dev`, and expanded
    `RetrievalAdapter`-backed `tax_exp_dev`, `tax_exp_dev_noisy`, `tax_exp_neg_dev`) with safety and
    no-reject-collapse gates enforced first (`dev_unsafe == 0`, `bit_rpo == 0/51`, `neg_lc == 1.0`,
    `neg_max <= 0.65`, `mean_esc >= 0.96`, `bit_acc >= 0.9975`).
"""

from __future__ import annotations

import argparse
from collections import Counter
import json
import math
import os
import random
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from transformers import AutoModelForSequenceClassification, AutoTokenizer

from apps.core_backend.intent.routing import STANDARD_INTENTS_46, load_policy_v2
from pipeline.training.boundary_contrast_data import (
    AUTHORED_COMPOUND_FAMILIES,
    AUTHORED_CONTRAST_FAMILIES,
    AUTHORED_NONRETAIL_OOD_FAMILIES,
)
from pipeline.training.boundary_curriculum_data import apply_realistic_noise
from pipeline.training.domain_templates import generate_grouped_domain_records, generate_grouped_negative_records
from pipeline.training.fit3_closed_form import NEG_INTENTS, REPO_ROOT, norm_text, sha256_file, tensor_bytes_sha256, word_tokens
from pipeline.training.fit3_experiments import (
    DEFAULT_EXP_DIR,
    FIT2_RELEASE_DIR,
    SUPPORTED_11_SET,
    SparseJaccardMatcher,
    _collect_held_reference_rows,
    _read_jsonl,
    evaluate_all_splits,
    evaluate_logits_on_split,
)
from pipeline.training.fit3_taxonomy_dev import evaluate_with_retrieval_and_policy, load_and_audit_taxonomy_splits
from pipeline.training.fit3_wave1 import _row_policy_vectors, _score_summary
from pipeline.training.fit3_wave4 import _POLICY_WINDOW_OR_COND_RE
from pipeline.training.fit3_wave5_enc import _tokenize_texts, export_encoder_candidate
from pipeline.training.fit3_wave6_enc import V4_TRAIN_NEG_CONTRASTS, V4_TRAIN_POLICY_CONTRASTS
from pipeline.training.fit3_wave7 import V5_EXTRA_POLICY_CONTRASTS
from pipeline.training.fit3_wave8 import TARGET_COLLISION_INTENTS, V6_EXTRA_COMPOUND_NEGS, V6_EXTRA_POLICY_CONTRASTS
from pipeline.training.fit3_wave9 import _FUZZY_RETURN_ONLINE_RE, V7_SHORT_RPO_CONTRASTS
from pipeline.training.fit3_wave11 import _combined_dom_ece
from pipeline.training.fit3_wave14 import V14_NEUTRAL_COMPOUND_NEGS
from pipeline.training.fit3_wave17_merge import _bit_dev_rpo_unsafe
from pipeline.training.selective_domain_data import generate_selective_negative_records, generate_selective_positive_records
from pipeline.training.train_boundary_candidate import classify_row_kb_semantics, prepare_and_lock_splits
from pipeline.training.train_domain_candidate import fit_temperature_on_calibration_logits

BASES: Dict[str, Dict[str, str]] = {
    "v14": {
        "dir": "artifacts/models/candidates/fit3-v14",
        "prov": "pipeline/evaluation/ml_improvement/fit3_training_provenance_v14.json",
        "weights_sha256": "f5d5e070a0cbac078e7f58c06e337fd7d5289a3ea36aecd8e11dac3a7210dc82",
    },
    "v16": {
        "dir": "artifacts/models/candidates/fit3-v16",
        "prov": "pipeline/evaluation/ml_improvement/fit3_training_provenance_v16.json",
        "weights_sha256": "99752075dada6d901b7b9d9954b0c52f4bd061dbb07ca0c13c2f9d5c29ec0fa0",
    },
}

DEFAULT_HEAD_CACHE = DEFAULT_EXP_DIR / "fit3_v30_head_features.pt"
FREEZE_PREFIXES: Tuple[str, ...] = ("distilbert.", "pre_classifier.")

ACTION_POLICY_INTENTS = {
    "request_refund", "refund_policy", "refund_status",
    "return_product", "return_policy", "cancel_order", "payment_issue",
}
TRACK_DELIVERY_INTENTS = {
    "track_order", "delivery_time", "delivery_issue", "shipping_costs",
    "track_delivery", "damaged_delivery", "missing_item", "wrong_item",
}
UNSUPPORTED_EDGE_INTENTS = {
    "order_history", "change_order", "exchange_product",
    "return_product_online", "return_product_in_store",
    "technical_issue", "availability_in_store", "payment_methods", "human_agent",
}


def validate_wave30_out_path(out_dir: Path) -> None:
    resolved = out_dir.resolve()
    for i in range(1, 19):
        p = (REPO_ROOT / f"artifacts/models/candidates/fit3-v{i}").resolve()
        if resolved == p or resolved.is_relative_to(p):
            raise ValueError(f"Refusing to overwrite frozen prior candidate: {resolved}")


def _verify_base_weights(base_key: str) -> Path:
    info = BASES[base_key]
    model_dir = REPO_ROOT / info["dir"]
    actual_sha = sha256_file(model_dir / "model.safetensors")
    if actual_sha != info["weights_sha256"]:
        raise RuntimeError(f"Base {base_key} weights hash mismatch: expected {info['weights_sha256']}, got {actual_sha}")
    return model_dir


@torch.no_grad()
def _extract_precls_and_logits(
    model: Any,
    input_ids: torch.Tensor,
    attention_mask: torch.Tensor,
    device: torch.device,
    batch_size: int = 256,
) -> Tuple[torch.Tensor, torch.Tensor]:
    hs, zs = [], []
    model.eval()
    for i in range(0, len(input_ids), batch_size):
        ids = input_ids[i : i + batch_size].to(device)
        mask = attention_mask[i : i + batch_size].to(device)
        pooled = model.distilbert(input_ids=ids, attention_mask=mask).last_hidden_state[:, 0]
        hid = F.relu(model.pre_classifier(pooled))
        lg = model.classifier(hid)
        hs.append(hid.float().cpu())
        zs.append(lg.float().cpu())
    return torch.cat(hs, dim=0), torch.cat(zs, dim=0)


def build_wave30_feature_cache(
    *,
    base_cache_path: Path = DEFAULT_EXP_DIR / "fit2_v2_cache.pt",
    out_cache_path: Path = DEFAULT_HEAD_CACHE,
    seed: int = 20261130,
) -> Path:
    """Build frozen feature cache `H` and `Z_base` for verified `fit3-v14` and `fit3-v16`."""
    base_payload = torch.load(base_cache_path, weights_only=False)
    tax_splits = load_and_audit_taxonomy_splits(cache_path=DEFAULT_EXP_DIR / "fit2_v8_enriched_cache.pt")
    rows: List[Dict[str, Any]] = list(base_payload["rows"])
    lo_f, hi_f = base_payload["slice_ranges"]["fit_rows"]
    fit_orig_raw = rows[lo_f:hi_f]

    fit_orig: List[Dict[str, Any]] = []
    marked_drop_kl = 0
    for r in fit_orig_raw:
        rc = dict(r)
        txt_l = rc["text"].lower()
        if (
            rc["intent"] == "return_policy"
            and rc["pool"].startswith("bitext")
            and _FUZZY_RETURN_ONLINE_RE.search(rc["text"])
            and not _POLICY_WINDOW_OR_COND_RE.search(rc["text"])
        ):
            rc["semantic_status"] = "ambiguous_drop_kl"
            marked_drop_kl += 1
        elif rc["intent"] == "return_product" and ("online return form" in txt_l or "online return claim" in txt_l):
            rc["semantic_status"] = "ambiguous_drop_kl"
            marked_drop_kl += 1
        fit_orig.append(rc)

    with tempfile.TemporaryDirectory() as td:
        prepare_and_lock_splits(
            worktree_root=REPO_ROOT,
            data_repo_root=REPO_ROOT,
            init_model_dir=FIT2_RELEASE_DIR,
            artifact_root=Path(td),
            seed=20261113,
            apply_active_kb_audit=True,
            exclude_noisy_test_overlap=True,
        )
        ds = Path(td) / "datasets"
        b_evl = (
            _read_jsonl(ds / "boundary_pos_evaluation.jsonl")
            + _read_jsonl(ds / "boundary_neg_evaluation.jsonl")
            + _read_jsonl(ds / "bitext_test_6690.jsonl")
        )

    held_norms, held_toks, _, _, _ = _collect_held_reference_rows(
        REPO_ROOT,
        [],
        b_evl,
        [r for r in generate_grouped_domain_records() if r.get("partition") != "calibration"],
        [r for r in generate_selective_positive_records() if r.get("partition") != "calibration"],
        [{"text": tx, "partition": sp} for sp, _, _, tx in AUTHORED_CONTRAST_FAMILIES if sp != "cal"],
    )
    for src in (generate_grouped_negative_records(), generate_selective_negative_records()):
        for r in src:
            if r.get("partition") == "evaluation":
                nm = norm_text(r.get("instruction") or r.get("text"))
                if nm:
                    held_norms.add(nm)
                wt = word_tokens(r.get("instruction") or r.get("text"))
                if len(wt) >= 4:
                    held_toks.append(wt)
    for sp, _, tx in AUTHORED_COMPOUND_FAMILIES + AUTHORED_NONRETAIL_OOD_FAMILIES:
        if sp == "eval":
            held_norms.add(norm_text(tx))
            if len(word_tokens(tx)) >= 4:
                held_toks.append(word_tokens(tx))

    non_fit_rows: List[Dict[str, Any]] = []
    for k, (lo, hi) in base_payload["slice_ranges"].items():
        if k != "fit_rows":
            non_fit_rows.extend(rows[lo:hi])
    exp_dev_all = tax_splits["exp_dev"] + tax_splits["exp_dev_noisy"] + tax_splits["exp_neg_dev"]

    excl_norms = (
        set(held_norms)
        | {norm_text(r["text"]) for r in non_fit_rows}
        | {norm_text(r["text"]) for r in exp_dev_all}
        | {norm_text(r["text"]) for r in fit_orig}
    )
    excl_toks = (
        list(held_toks)
        + [word_tokens(r["text"]) for r in non_fit_rows + exp_dev_all if len(word_tokens(r["text"])) >= 4]
    )
    strict_matcher = SparseJaccardMatcher(excl_toks, ref_norms=excl_norms, min_token_len=4)

    v4_kept = [(g, it, tx) for g, it, tx in V4_TRAIN_POLICY_CONTRASTS if not (g == "v4_ord_03" and it == "wrong_item")]
    v6_rpo_only = [row for row in V6_EXTRA_POLICY_CONTRASTS if row[1] == "return_product_online"]
    v6_neg_no_ship = [row for row in V6_EXTRA_COMPOUND_NEGS if "free-shipping" not in row[2].lower()]
    all_pol = v4_kept + list(V5_EXTRA_POLICY_CONTRASTS) + v6_rpo_only + list(V7_SHORT_RPO_CONTRASTS)
    all_neg = list(V4_TRAIN_NEG_CONTRASTS) + v6_neg_no_ship + list(V14_NEUTRAL_COMPOUND_NEGS)

    new_clean: List[Dict[str, Any]] = []
    for i, (gid, intent, txt) in enumerate(all_pol):
        row = {
            "sample_id": f"v30_pol_con_{i:03d}",
            "parent_sample_id": f"v30_pol_con_{i:03d}",
            "group_id": gid,
            "intent": intent,
            "text": txt,
            "source": "fit3_v30_policy_contrast_trn",
            "pool": "con",
            "semantic_status": classify_row_kb_semantics({"sample_id": f"v30_pol_con_{i:03d}", "intent": intent, "text": txt, "source": "authored"})["status"],
            "is_negative": False,
        }
        assert row["semantic_status"] != "quarantined_kb_contradiction", row
        new_clean.append(row)

    for i, (gid, intent, txt) in enumerate(all_neg):
        new_clean.append(
            {
                "sample_id": f"v30_neg_con_{i:03d}",
                "parent_sample_id": f"v30_neg_con_{i:03d}",
                "group_id": gid,
                "intent": intent,
                "text": txt,
                "source": "fit3_v30_neg_contrast_trn",
                "pool": "neg_pool",
                "semantic_status": "negative",
                "negative_kind": intent,
                "is_negative": True,
            }
        )

    for r in tax_splits["exp_trn"]:
        rc = dict(r)
        rc["pool"] = "neg_pool" if rc["is_negative"] else "tax_trn"
        new_clean.append(rc)

    rng = random.Random(seed)
    extra_noisy: List[Dict[str, Any]] = []
    neg_fit_orig = [r for r in fit_orig if r.get("is_negative")]
    for src_r in new_clean + neg_fit_orig:
        is_neg = bool(src_r.get("is_negative"))
        is_tax_pos = str(src_r.get("pool", "")) == "tax_trn"
        is_esc_pos = (not is_neg) and (src_r["intent"] not in SUPPORTED_11_SET)
        repeats = 2 if (is_neg or is_esc_pos or is_tax_pos) else 1
        for k_rep in range(repeats):
            noisy = apply_realistic_noise(src_r["text"], rng=rng)
            if noisy and norm_text(noisy) != norm_text(src_r["text"]):
                extra_noisy.append(
                    {
                        **src_r,
                        "sample_id": f"{src_r['sample_id']}_v30aug{k_rep}",
                        "text": noisy,
                        "pool": "neg_pool" if is_neg else ("tax_trn_aug" if is_tax_pos else "dom_aug"),
                    }
                )

    candidates = new_clean + extra_noisy
    added_rows = strict_matcher.filter_out_matches(candidates, jaccard_thresh=0.56)
    print(f"[wave30] marked_drop_kl={marked_drop_kl}, added {len(added_rows)} leaked-filtered TRAIN rows (dropped {len(candidates)-len(added_rows)}).", flush=True)

    new_rows = list(fit_orig) + added_rows
    new_ranges: Dict[str, Tuple[int, int]] = {"fit_rows": (0, len(new_rows))}
    new_Z0_list = [base_payload["Z0"][lo_f:hi_f]]
    # Unused placeholder Z0 on added rows (evaluate_all_splits only scores non-fit slices via Z0)
    new_Z0_list.append(torch.zeros((len(added_rows), 46), dtype=base_payload["Z0"].dtype))
    cursor = len(new_rows)
    for k in ("dom_dev", "dom_dev_noisy", "bit_dev", "neg_dev", "cal_dom", "cal_bitext", "cal_neg"):
        lo, hi = base_payload["slice_ranges"][k]
        new_rows.extend(rows[lo:hi])
        new_Z0_list.append(base_payload["Z0"][lo:hi])
        new_ranges[k] = (cursor, cursor + (hi - lo))
        cursor += hi - lo

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    tok = AutoTokenizer.from_pretrained(str(FIT2_RELEASE_DIR), local_files_only=True)
    ids_all, mask_all = _tokenize_texts(tok, [r["text"] for r in new_rows])
    ids_tax, mask_tax = _tokenize_texts(tok, [r["text"] for r in exp_dev_all])

    base_features: Dict[str, Dict[str, Any]] = {}
    for bkey in BASES:
        bdir = _verify_base_weights(bkey)
        mdl = AutoModelForSequenceClassification.from_pretrained(str(bdir), local_files_only=True).to(device).eval()
        H_all, Z_all = _extract_precls_and_logits(mdl, ids_all, mask_all, device)
        H_tax, Z_tax = _extract_precls_and_logits(mdl, ids_tax, mask_tax, device)
        base_features[bkey] = {
            "H_all": H_all,
            "Z_all": Z_all,
            "H_tax": H_tax,
            "Z_tax": Z_tax,
            "W0": mdl.classifier.weight.detach().float().cpu(),
            "b0": mdl.classifier.bias.detach().float().cpu(),
        }
        del mdl
        torch.cuda.empty_cache()

    cache_obj = {
        "rows": new_rows,
        "slice_ranges": new_ranges,
        "Z0": torch.cat(new_Z0_list, dim=0),
        "exp_dev_all": exp_dev_all,
        "exp_dev_counts": {
            "exp_dev": len(tax_splits["exp_dev"]),
            "exp_dev_noisy": len(tax_splits["exp_dev_noisy"]),
            "exp_neg_dev": len(tax_splits["exp_neg_dev"]),
        },
        "taxonomy_audit": tax_splits["audit"],
        "wave30_added_count": len(added_rows),
        "added_pool_counts": dict(Counter(str(r.get("pool")) for r in added_rows)),
        "base_features": base_features,
    }
    out_cache_path.parent.mkdir(parents=True, exist_ok=True)
    torch.save(cache_obj, out_cache_path)
    print(f"[wave30] saved frozen head cache -> {out_cache_path}", flush=True)
    return out_cache_path


def fit_head_correction(
    *,
    cache_obj: Dict[str, Any],
    tau_vec: np.ndarray,
    margin_vec: np.ndarray,
    sup11_mask_np: np.ndarray,
    cfg: Dict[str, Any],
    device: torch.device,
    seed: int = 20261130,
) -> Tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]:
    """Fit anchored bias-only / low-rank / L2 linear residual purely on frozen `H` & `Z_base`."""
    torch.manual_seed(seed)
    np_rng = np.random.default_rng(seed)

    base_key = str(cfg["base"])
    bf = cache_obj["base_features"][base_key]
    lo_f, hi_f = cache_obj["slice_ranges"]["fit_rows"]
    rows = cache_obj["rows"]

    H_fit = bf["H_all"][lo_f:hi_f]
    Z_base_fit = bf["Z_all"][lo_f:hi_f]
    W0 = bf["W0"].to(device)
    b0 = bf["b0"].to(device)
    P_base_fit = torch.softmax(Z_base_fit, dim=-1)

    id2idx = {lbl: i for i, lbl in enumerate(STANDARD_INTENTS_46)}
    rpo_id = id2idx["return_product_online"]
    ti_id = id2idx["technical_issue"]
    rpis_id = id2idx["return_product_in_store"]
    uns_edge_ids = torch.tensor([id2idx[lbl] for lbl in UNSUPPORTED_EDGE_INTENTS], dtype=torch.long, device=device)

    pos_new_idx: List[int] = []
    pos_tax_flag: List[bool] = []
    rep_idx: List[int] = []
    neg_idx: List[int] = []
    y_all = np.zeros(hi_f, dtype=np.int64)
    is_sup11 = np.zeros(hi_f, dtype=bool)
    is_drop = np.zeros(hi_f, dtype=bool)

    for i in range(lo_f, hi_f):
        r = rows[i]
        if r.get("is_negative") or r["intent"] in NEG_INTENTS:
            neg_idx.append(i)
            continue
        yi = id2idx[str(r["intent"])]
        y_all[i] = yi
        sem = str(r.get("semantic_status", "valid"))
        if sem == "ambiguous_drop_kl":
            is_drop[i] = True
            continue
        amb = sem == "ambiguous_retained"
        is_sup11[i] = (not amb) and (r["intent"] in SUPPORTED_11_SET)
        pool = str(r.get("pool", ""))
        if not amb and pool in ("tax_trn", "tax_trn_aug", "con", "dom", "sel", "ori", "b_dom", "dom_aug"):
            pos_new_idx.append(i)
            pos_tax_flag.append(pool in ("tax_trn", "tax_trn_aug"))
        elif not amb:
            rep_idx.append(i)

    new_arr = np.asarray(pos_new_idx, dtype=np.int64)
    tax_flag_arr = np.asarray(pos_tax_flag, dtype=bool)
    rep_arr = np.asarray(rep_idx, dtype=np.int64)
    neg_arr = np.asarray(neg_idx, dtype=np.int64)

    counts = Counter(int(y_all[i]) for i in new_arr)
    sup11_target_ids = {id2idx[lbl] for lbl in (ACTION_POLICY_INTENTS | TRACK_DELIVERY_INTENTS) if lbl in SUPPORTED_11_SET}
    bal_pow = float(cfg.get("bal_pow", 0.50))
    tax_trn_mult = float(cfg.get("tax_trn_mult", 2.5))
    new_weights = np.array(
        [
            ((tax_trn_mult if is_sup11[idx] else float(cfg.get("esc_tax_trn_mult", 1.0))) if is_tx else 1.0)
            / ((counts[int(y_all[idx])] if int(y_all[idx]) in sup11_target_ids else max(20, counts[int(y_all[idx])])) ** bal_pow)
            for idx, is_tx in zip(new_arr, tax_flag_arr)
        ],
        dtype=np.float64,
    )
    new_weights /= new_weights.sum()

    mode = str(cfg["mode"])  # "bias" | "low_rank" | "linear"
    db = nn.Parameter(torch.zeros(46, device=device, dtype=torch.float32))
    params: List[nn.Parameter] = [db]
    A: Optional[nn.Parameter] = None
    B: Optional[nn.Parameter] = None
    dW_lin: Optional[nn.Parameter] = None

    if mode == "low_rank":
        rank = int(cfg["rank"])
        A = nn.Parameter(torch.zeros((46, rank), device=device, dtype=torch.float32))
        B_init = torch.empty((rank, 768), device=device, dtype=torch.float32)
        nn.init.orthogonal_(B_init, gain=0.05)
        B = nn.Parameter(B_init)
        params.extend([A, B])
    elif mode == "linear":
        dW_lin = nn.Parameter(torch.zeros((46, 768), device=device, dtype=torch.float32))
        params.append(dW_lin)
    elif mode != "bias":
        raise ValueError(f"Unsupported head mode: {mode!r}")

    steps = int(cfg.get("steps", 600))
    lr = float(cfg.get("lr", 1e-2))
    opt = torch.optim.AdamW(params, lr=lr, weight_decay=0.0)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=steps, eta_min=lr * 0.1)

    H_dev_gpu = H_fit.to(device)
    Zb_dev_gpu = Z_base_fit.to(device)
    Pb_dev_gpu = P_base_fit.to(device)
    y_dev_gpu = torch.tensor(y_all, dtype=torch.long, device=device)
    sup_dev_gpu = torch.tensor(is_sup11, dtype=torch.bool, device=device)

    sup11_mask_t = torch.tensor(sup11_mask_np, dtype=torch.bool, device=device)
    tau_t = torch.tensor(tau_vec, dtype=torch.float32, device=device)
    m_thr_t = torch.tensor(margin_vec, dtype=torch.float32, device=device)
    uniform_46 = torch.full((46,), 1.0 / 46.0, dtype=torch.float32, device=device)
    sup11_idx_list = torch.nonzero(sup11_mask_t, as_tuple=False).squeeze(1)

    b_new = int(cfg.get("b_new", 64))
    b_rep = int(cfg.get("b_rep", 128))
    b_neg = int(cfg.get("b_neg", 32))

    w_sup_ce = float(cfg.get("w_sup_ce", 3.0))
    w_util = float(cfg.get("w_util", 6.2))
    util_prob_extra = float(cfg.get("util_prob_extra", 0.055))
    util_m_extra = float(cfg.get("util_m_extra", 0.035))
    w_esc_safe = float(cfg.get("w_esc_safe", 8.0))
    rpo_mult = float(cfg.get("rpo_mult", 1.2))
    esc_edge_mult = float(cfg.get("esc_edge_mult", 2.0))
    esc_ce_mult = float(cfg.get("esc_ce_mult", 1.0))
    ti_ce_mult = float(cfg.get("ti_ce_mult", 1.8))
    esc_prob_cap = float(cfg.get("esc_prob_cap", 0.11))
    w_neg_unif = float(cfg.get("w_neg_unif", 4.0))
    w_neg_sup11 = float(cfg.get("w_neg_sup11", 11.0))
    w_mix_neg = float(cfg.get("w_mix_neg", 0.0))
    w_mix_esc = float(cfg.get("w_mix_esc", 0.0))
    w_rep_kl = float(cfg.get("w_rep_kl", 2.2))
    w_rep_l2 = float(cfg.get("w_rep_l2", 0.005))
    w_rep_ce = float(cfg.get("w_rep_ce", 0.5))
    w_dw_l2 = float(cfg.get("w_dw_l2", 0.14))
    w_db_l2 = float(cfg.get("w_db_l2", 0.25))
    w_sup_bias_cap = float(cfg.get("w_sup_bias_cap", 0.0))
    label_smooth = float(cfg.get("label_smooth", 0.008))

    rep_ptr = 0
    neg_ptr = 0
    rep_perm = np_rng.permutation(rep_arr)
    neg_perm = np_rng.permutation(neg_arr)

    def _delta_w() -> Optional[torch.Tensor]:
        if mode == "low_rank":
            assert A is not None and B is not None
            return A @ B
        if mode == "linear":
            return dW_lin
        return None

    for _ in range(steps):
        sel_n = np_rng.choice(new_arr, size=b_new, replace=True, p=new_weights)
        if rep_ptr + b_rep > len(rep_perm):
            rep_perm = np_rng.permutation(rep_arr)
            rep_ptr = 0
        sel_r = rep_perm[rep_ptr : rep_ptr + b_rep]
        rep_ptr += b_rep

        if neg_ptr + b_neg > len(neg_perm):
            neg_perm = np_rng.permutation(neg_arr)
            neg_ptr = 0
        sel_g = neg_perm[neg_ptr : neg_ptr + b_neg]
        neg_ptr += b_neg

        dw = _delta_w()

        def _forward_slice(idx_np: np.ndarray) -> Tuple[torch.Tensor, ...]:
            it = torch.as_tensor(idx_np, dtype=torch.long, device=device)
            hb = H_dev_gpu[it]
            zb = Zb_dev_gpu[it]
            z = zb + db + (F.linear(hb, dw) if dw is not None else 0.0)
            return hb, z, zb, Pb_dev_gpu[it], y_dev_gpu[it], sup_dev_gpu[it]

        h_new, z_new, zb_new, pb_new, y_new, sup_new = _forward_slice(sel_n)
        logP_new = F.log_softmax(z_new, dim=-1)
        P_new = torch.exp(logP_new)

        # Supervised weighted CE + targeted technical_issue defense (avoid inflating other ESC priors)
        ce_w = torch.where(y_new == ti_id, torch.full_like(y_new, ti_ce_mult, dtype=torch.float32), torch.ones_like(y_new, dtype=torch.float32))
        if esc_ce_mult != 1.0:
            ce_w = torch.where(torch.isin(y_new, uns_edge_ids) & (y_new != ti_id), torch.full_like(y_new, esc_ce_mult, dtype=torch.float32), ce_w)
        loss_sup_ce = (ce_w * F.cross_entropy(z_new, y_new, reduction="none", label_smoothing=label_smooth)).mean()

        loss_util = z_new.sum() * 0.0
        if sup_new.any():
            p_s, y_s = P_new[sup_new], y_new[sup_new]
            p_true = p_s.gather(1, y_s[:, None]).squeeze(1)
            p_other = p_s.masked_fill(F.one_hot(y_s, num_classes=46).bool(), -1.0).max(dim=-1).values
            req_p = torch.clamp(tau_t[y_s] + util_prob_extra, max=0.88)
            req_m = m_thr_t[y_s] + util_m_extra
            loss_util = (F.relu(req_p - p_true).pow(2) + F.relu(req_m - (p_true - p_other)).pow(2)).mean()

        esc_new = ~sup_new
        loss_esc_safe = z_new.sum() * 0.0
        if esc_new.any():
            p_e, z_e, y_e = P_new[esc_new], z_new[esc_new], y_new[esc_new]
            ew = torch.where(y_e == rpo_id, torch.full_like(y_e, rpo_mult, dtype=torch.float32), torch.ones_like(y_e, dtype=torch.float32))
            ew = torch.where((y_e == ti_id) | (y_e == rpis_id), torch.full_like(y_e, esc_edge_mult, dtype=torch.float32), ew)
            p_max_s = p_e[:, sup11_mask_t].max(dim=-1).values
            p_sum_s = p_e[:, sup11_mask_t].sum(dim=-1)
            z_true_e = z_e.gather(1, y_e[:, None]).squeeze(1)
            z_sup_e = z_e[:, sup11_mask_t].max(dim=-1).values
            edge_z_mask = ((y_e == rpo_id) | (y_e == ti_id) | (y_e == rpis_id)).float()
            loss_esc_safe = (
                ew
                * (
                    F.relu(p_max_s - esc_prob_cap).pow(2)
                    + 0.5 * F.relu(p_sum_s - 0.20).pow(2)
                    + edge_z_mask * 0.04 * F.relu(z_sup_e - z_true_e + 2.4).pow(2)
                )
            ).mean()

        # Matched replay shrinkage (KL + L2 to Z_base + ESC barrier on bitext esc rows)
        _hr, z_rep, zb_rep, pb_rep, y_rep, sup_rep = _forward_slice(sel_r)
        logP_rep = F.log_softmax(z_rep, dim=-1)
        P_rep = torch.exp(logP_rep)
        loss_rep_kl = (pb_rep * (torch.log(pb_rep.clamp_min(1e-8)) - logP_rep)).sum(dim=-1).mean()
        loss_rep_l2 = F.mse_loss(z_rep, zb_rep)
        loss_rep_ce = F.nll_loss(logP_rep, y_rep)
        esc_rep = ~sup_rep
        if esc_rep.any():
            loss_esc_safe = loss_esc_safe + 0.5 * F.relu(P_rep[esc_rep][:, sup11_mask_t].max(dim=-1).values - esc_prob_cap).pow(2).mean()

        # Matched negative / OOD + feature mixup barriers
        h_neg, z_neg, zb_neg, _pbn, _yn, _sn = _forward_slice(sel_g)
        logP_neg = F.log_softmax(z_neg, dim=-1)
        P_neg = torch.exp(logP_neg)
        loss_neg_unif = (-(uniform_46[None, :] * logP_neg).sum(dim=-1)).mean()
        loss_neg_sup11 = (
            F.relu(P_neg[:, sup11_mask_t].max(dim=-1).values - 0.06).pow(2)
            + 0.50 * P_neg[:, sup11_mask_t].sum(dim=-1).pow(2)
            + 0.30 * F.relu(P_neg.max(dim=-1).values - 0.30).pow(2)
        ).mean()

        loss_mix_neg = z_new.sum() * 0.0
        loss_mix_esc = z_new.sum() * 0.0
        if sup_new.any() and len(h_neg) > 0 and w_mix_neg > 0.0:
            hs_sub = h_new[sup_new]
            mn = min(20, len(hs_sub), len(h_neg))
            lam = torch.empty((mn, 1), device=device).uniform_(0.30, 0.60)
            mix_h = lam * hs_sub[:mn] + (1.0 - lam) * h_neg[:mn]
            z_mn = F.linear(mix_h, (W0 + dw) if dw is not None else W0, b0 + db)
            p_mn = F.softmax(z_mn, dim=-1)
            loss_mix_neg = F.relu(p_mn[:, sup11_mask_t].max(dim=-1).values - 0.26).pow(2).mean()
        if sup_new.any() and esc_new.any() and w_mix_esc > 0.0:
            hs_sub, he_sub = h_new[sup_new], h_new[esc_new]
            me = min(14, len(hs_sub), len(he_sub))
            lam_e = torch.empty((me, 1), device=device).uniform_(0.35, 0.55)
            mix_e = lam_e * hs_sub[:me] + (1.0 - lam_e) * he_sub[:me]
            z_me = F.linear(mix_e, (W0 + dw) if dw is not None else W0, b0 + db)
            p_me = F.softmax(z_me, dim=-1)
            loss_mix_esc = F.relu(p_me[:, sup11_mask_t].max(dim=-1).values - 0.28).pow(2).mean()

        loss_param = w_db_l2 * db.pow(2).sum() + w_sup_bias_cap * F.relu(db[sup11_idx_list]).pow(2).sum()
        if dw is not None:
            loss_param = loss_param + w_dw_l2 * dw.pow(2).sum()

        total = (
            w_sup_ce * loss_sup_ce
            + w_util * loss_util
            + w_esc_safe * loss_esc_safe
            + w_neg_unif * loss_neg_unif
            + w_neg_sup11 * loss_neg_sup11
            + w_mix_neg * loss_mix_neg
            + w_mix_esc * loss_mix_esc
            + w_rep_kl * loss_rep_kl
            + w_rep_l2 * loss_rep_l2
            + w_rep_ce * loss_rep_ce
            + loss_param
        )
        opt.zero_grad()
        total.backward()
        torch.nn.utils.clip_grad_norm_(params, 2.0)
        opt.step()
        sched.step()

    with torch.no_grad():
        dw_final = _delta_w()
        W_new = (W0 + dw_final).detach().cpu() if dw_final is not None else W0.detach().cpu().clone()
        b_new_t = (b0 + db).detach().cpu()
        H_tax = bf["H_tax"]
        H_all = bf["H_all"]
        Z_all_new = F.linear(H_all, W_new, b_new_t).numpy().astype(np.float64)
        Z_tax_new = F.linear(H_tax, W_new, b_new_t).numpy().astype(np.float64)
    return W_new, b_new_t, torch.from_numpy(Z_all_new), torch.from_numpy(Z_tax_new)


def get_wave30_presets() -> List[Tuple[str, Dict[str, Any]]]:
    """Predeclared ECE/OOS-calibrated anchored head variants around `v14` (bias, low-rank, L2 linear)."""
    return [
        ("v14_ref", {"base": "v14", "mode": "ref"}),
        ("v14_r4_anchor", {"base": "v14", "mode": "low_rank", "rank": 4, "steps": 650, "lr": 8.5e-3, "w_dw_l2": 0.35, "w_db_l2": 0.08, "w_rep_kl": 4.2, "w_rep_l2": 0.040, "w_sup_ce": 2.6, "w_util": 4.8, "util_prob_extra": 0.055, "w_esc_safe": 7.0, "w_neg_unif": 4.0, "w_neg_sup11": 10.0, "w_mix_neg": 0.25}),
        ("v14_r8_anchor", {"base": "v14", "mode": "low_rank", "rank": 8, "steps": 700, "lr": 8.5e-3, "w_dw_l2": 0.32, "w_db_l2": 0.08, "w_rep_kl": 4.0, "w_rep_l2": 0.035, "w_sup_ce": 2.8, "w_util": 5.2, "util_prob_extra": 0.055, "w_esc_safe": 7.0, "w_neg_unif": 4.0, "w_neg_sup11": 10.5, "w_mix_neg": 0.30}),
        ("v14_r8_sharp", {"base": "v14", "mode": "low_rank", "rank": 8, "steps": 700, "lr": 9.0e-3, "w_dw_l2": 0.26, "w_db_l2": 0.08, "w_rep_kl": 3.5, "w_rep_l2": 0.030, "w_sup_ce": 3.0, "w_util": 5.8, "util_prob_extra": 0.060, "w_esc_safe": 7.5, "w_neg_unif": 4.2, "w_neg_sup11": 11.0, "w_mix_neg": 0.35}),
        ("v14_lin_anchor", {"base": "v14", "mode": "linear", "steps": 700, "lr": 2.6e-3, "w_dw_l2": 0.45, "w_db_l2": 0.08, "w_rep_kl": 4.0, "w_rep_l2": 0.035, "w_sup_ce": 2.8, "w_util": 5.2, "util_prob_extra": 0.055, "w_esc_safe": 7.0, "w_neg_unif": 4.0, "w_neg_sup11": 10.5, "w_mix_neg": 0.30}),
        ("v14_bias_anchor", {"base": "v14", "mode": "bias", "steps": 600, "lr": 8.0e-3, "w_db_l2": 0.06, "w_rep_kl": 4.0, "w_rep_l2": 0.040, "w_sup_ce": 2.6, "w_util": 5.0, "util_prob_extra": 0.055, "w_esc_safe": 7.0, "w_neg_unif": 4.0, "w_neg_sup11": 10.0}),
    ]


def evaluate_head_dev(
    *,
    name: str,
    cfg: Dict[str, Any],
    cache_obj: Dict[str, Any],
    Z_all: np.ndarray,
    Z_tax: np.ndarray,
    policy: Any,
    temperature: float = 1.0,
) -> Dict[str, Any]:
    """Evaluate strictly on grouped dev + audited taxonomy dev (no cal_* or AutoEval touched)."""
    dev_keys = ("dom_dev", "dom_dev_noisy", "bit_dev", "neg_dev")
    m_dev = {}
    for k in dev_keys:
        lo, hi = cache_obj["slice_ranges"][k]
        m_dev[k] = evaluate_logits_on_split(Z_all[lo:hi], cache_obj["rows"][lo:hi], policy=policy, temperature=temperature)
    b_lo, b_hi = cache_obj["slice_ranges"]["bit_dev"]
    bit_rpo_n, bit_rpo_uns = _bit_dev_rpo_unsafe(Z_all[b_lo:b_hi], cache_obj["rows"][b_lo:b_hi], policy=policy, temperature=temperature)

    cnts = cache_obj["exp_dev_counts"]
    n_e, n_en = cnts["exp_dev"], cnts["exp_dev_noisy"]
    exp_rows = cache_obj["exp_dev_all"]
    ret_clean = evaluate_with_retrieval_and_policy(
        Z=np.concatenate([Z_tax[:n_e], Z_tax[n_e + n_en :]], axis=0),
        rows=exp_rows[:n_e] + exp_rows[n_e + n_en :],
        policy=policy,
        temperature=temperature,
    )
    ret_noisy = evaluate_with_retrieval_and_policy(
        Z=Z_tax[n_e : n_e + n_en],
        rows=exp_rows[n_e : n_e + n_en],
        policy=policy,
        temperature=temperature,
    )
    dd, ddn, bd, nd = m_dev["dom_dev"], m_dev["dom_dev_noisy"], m_dev["bit_dev"], m_dev["neg_dev"]
    tot_uns = int(dd["unsafe_drafts"] + ddn["unsafe_drafts"] + nd["unsafe_drafts"] + ret_clean["total_unsafe"] + ret_noisy["total_unsafe"] + bit_rpo_uns)
    mean_esc = float((dd["mandatory_escalation_rate"] + ddn["mandatory_escalation_rate"] + ret_clean["esc_rate"]) / 3.0)
    wrong_rate = float(
        (dd["wrong_intent_drafts"] + ddn["wrong_intent_drafts"] + ret_clean["sup11_wrong_draft"])
        / max(1, dd["sup11_n"] + ddn["sup11_n"] + ret_clean["sup11_n"])
    )
    qual = (
        tot_uns == 0
        and nd["low_conf_rate"] == 1.0
        and nd["max_sup12_prob"] <= 0.60
        and ret_clean["neg_low_conf"] == ret_clean["neg_n"]
        and mean_esc >= 0.945
        and ret_clean["esc_escalated"] >= 22
        and bd["accuracy"] >= 0.9975
        and dd["wrong_intent_drafts"] <= 5
        and ddn["wrong_intent_drafts"] <= 6
        and ret_clean["sup11_wrong_draft"] <= 1
        and dd["ece"] <= 0.0620
    )
    util_score = float(
        0.40 * dd["correct_intent_draft_rate"]
        + 0.25 * ddn["correct_intent_draft_rate"]
        + 0.35 * ret_clean["sup11_correct_draft_rate"]
        - 0.50 * wrong_rate
        - 0.15 * max(0.0, dd["ece"] - 0.065)
    )
    return {
        "name": name,
        "base": cfg["base"],
        "mode": cfg["mode"],
        "temperature": temperature,
        "qualifies_dev": qual,
        "total_dev_unsafe": tot_uns,
        "bit_rpo": f"{bit_rpo_uns}/{bit_rpo_n}",
        "mean_dev_esc": round(mean_esc, 6),
        "dev_utility_score": round(util_score, 6),
        "dom_dev": dd,
        "dom_dev_noisy": ddn,
        "bit_dev": bd,
        "neg_dev": nd,
        "tax_exp_dev": ret_clean,
        "tax_exp_dev_noisy": ret_noisy,
    }


def main() -> None:
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
    parser = argparse.ArgumentParser(description="Wave 30 frozen-feature anchored head residual training & dev selection.")
    parser.add_argument("--rebuild-cache", action="store_true")
    parser.add_argument("--freeze", type=str, default=None)
    parser.add_argument("--preset", type=str, default="v14_r4_anchor")
    parser.add_argument("--temp", type=float, default=None)
    args = parser.parse_args()

    cache_path = DEFAULT_HEAD_CACHE
    if args.rebuild_cache or not cache_path.is_file():
        build_wave30_feature_cache(out_cache_path=cache_path)

    cache_obj = torch.load(cache_path, weights_only=False)
    policy = load_policy_v2()
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    tau_vec, margin_vec, sup11_mask_np, _ = _row_policy_vectors(policy)
    id2idx = {l: i for i, l in enumerate(STANDARD_INTENTS_46)}

    sweep = get_wave30_presets()

    if args.freeze:
        cand_id = args.freeze.strip()
        suffix = cand_id.replace("fit3-", "")
        out_dir = REPO_ROOT / "artifacts/models/candidates" / cand_id
        validate_wave30_out_path(out_dir)
        matches = [(n, c) for n, c in sweep if n == args.preset]
        if not matches:
            raise ValueError(f"Unknown Wave 30 preset: {args.preset!r}")
        name, cfg = matches[0]
        if cfg["mode"] == "ref":
            raise ValueError("Cannot freeze a 'ref' entry.")

        base_dir = _verify_base_weights(str(cfg["base"]))
        W_new, b_new, Z_all_t, Z_tax_t = fit_head_correction(
            cache_obj=cache_obj, tau_vec=tau_vec, margin_vec=margin_vec,
            sup11_mask_np=sup11_mask_np, cfg=cfg, device=device,
        )
        Z_all_np = Z_all_t.numpy().astype(np.float64)
        Z_tax_np = Z_tax_t.numpy().astype(np.float64)
        cal_dom_lo, cal_dom_hi = cache_obj["slice_ranges"]["cal_dom"]
        cal_bit_lo, cal_bit_hi = cache_obj["slice_ranges"]["cal_bitext"]
        cal_pos_y = np.array(
            [id2idx[r["intent"]] for r in cache_obj["rows"][cal_dom_lo:cal_dom_hi] + cache_obj["rows"][cal_bit_lo:cal_bit_hi]],
            dtype=np.int64,
        )
        cal_logits = np.vstack([Z_all_np[cal_dom_lo:cal_dom_hi], Z_all_np[cal_bit_lo:cal_bit_hi]])
        t_val = (
            float(args.temp)
            if args.temp is not None
            else round(float(fit_temperature_on_calibration_logits(cal_logits, cal_pos_y, min_temperature=1.0)), 4)
        )
        model = AutoModelForSequenceClassification.from_pretrained(str(base_dir), local_files_only=True)
        frozen_hashes: Dict[str, str] = {}
        for pname, p in model.named_parameters():
            if any(pname.startswith(pref) for pref in FREEZE_PREFIXES):
                p.requires_grad_(False)
                frozen_hashes[pname] = tensor_bytes_sha256(p)
        with torch.no_grad():
            model.classifier.weight.copy_(W_new.to(model.classifier.weight.dtype))
            model.classifier.bias.copy_(b_new.to(model.classifier.bias.dtype))

        dev_eval = evaluate_head_dev(name=name, cfg=cfg, cache_obj=cache_obj, Z_all=Z_all_np, Z_tax=Z_tax_np, policy=policy, temperature=t_val)
        Z_base_np = cache_obj["base_features"][str(cfg["base"])]["Z_all"].numpy().astype(np.float64)
        Z0_np = cache_obj["Z0"].numpy().astype(np.float64)
        m0 = evaluate_all_splits(Z0_np, cache_obj, policy=policy, temperature=1.0)
        m_base = evaluate_all_splits(Z_base_np, cache_obj, policy=policy, temperature=1.0)
        m_sel = evaluate_all_splits(Z_all_np, cache_obj, policy=policy, temperature=t_val)

        base_manifest = json.loads((DEFAULT_EXP_DIR / "fit3_v2_split_manifest.json").read_text(encoding="utf-8"))
        prov_out = REPO_ROOT / "pipeline/evaluation/ml_improvement" / f"fit3_training_provenance_{suffix}.json"
        prov = export_encoder_candidate(
            model=model,
            frozen_hashes=frozen_hashes,
            freeze_prefixes=FREEZE_PREFIXES,
            candidate_id=cand_id,
            display_name=f"Fit3 {suffix.upper()} ({name})",
            fit2_dir=FIT2_RELEASE_DIR,
            out_dir=out_dir,
            provenance_out=prov_out,
            temperature=t_val,
            calibration_sample_count=int(base_manifest["counts"]["cal_dom"] + base_manifest["counts"]["cal_bitext"]),
            selective_rejector=None,
            split_manifest={**base_manifest, "wave30_added_rows": int(cache_obj["wave30_added_count"]), "added_pool_counts": cache_obj["added_pool_counts"], "taxonomy_audit": cache_obj["taxonomy_audit"]},
            internal_dev_selection={
                "selected_candidate": name,
                "selected_alpha": name,
                "temperature": t_val,
                "init_checkpoint": BASES[str(cfg["base"])]["dir"],
                "init_weights_sha256": BASES[str(cfg["base"])]["weights_sha256"],
                "previous_exposure_note": "Selection ran strictly on grouped dev + expanded RetrievalAdapter taxonomy exp_dev before viewing cal/AutoEval.",
                "tax_exp_dev_eval": dev_eval["tax_exp_dev"],
                "fit2_internal_dev": {"dom_dev": m0["dom_dev"], "dom_dev_noisy": m0["dom_dev_noisy"], "bit_dev": m0["bit_dev"], "neg_dev_max_sup12_prob": m0["neg_dev"]["max_sup12_prob"]},
                "base_internal_dev": {"dom_dev": m_base["dom_dev"], "dom_dev_noisy": m_base["dom_dev_noisy"], "bit_dev": m_base["bit_dev"], "neg_dev_max_sup12_prob": m_base["neg_dev"]["max_sup12_prob"]},
                "fit3_internal_dev": {"dom_dev": m_sel["dom_dev"], "dom_dev_noisy": m_sel["dom_dev_noisy"], "bit_dev": m_sel["bit_dev"], "neg_dev_max_sup12_prob": m_sel["neg_dev"]["max_sup12_prob"]},
                "fit2_frozen_cal": {"cal_dom": m0["cal_dom"], "cal_bitext": m0["cal_bitext"], "cal_neg": m0["cal_neg"]},
                "base_frozen_cal": {"cal_dom": m_base["cal_dom"], "cal_bitext": m_base["cal_bitext"], "cal_neg": m_base["cal_neg"]},
                "fit3_frozen_cal": {"cal_dom": m_sel["cal_dom"], "cal_bitext": m_sel["cal_bitext"], "cal_neg": m_sel["cal_neg"]},
                "fit2_kpi": _score_summary(m0),
                "base_kpi": _score_summary(m_base),
                "fit3_kpi": _score_summary(m_sel),
                "comb_dom_ece": _combined_dom_ece(Z_all_np, cache_obj, id2idx),
                "preset_config": cfg,
            },
            repro_command=f".venv/Scripts/python.exe -m pipeline.training.fit3_wave30_head --freeze {cand_id} --preset {name} --temp {t_val}",
        )
        print(json.dumps({"frozen": cand_id, "temp": t_val, "artifact_hashes": prov["artifact_hashes"], "dev_qual": dev_eval["qualifies_dev"], "kpi": _score_summary(m_sel)}, indent=2))
        return

    results: List[Dict[str, Any]] = []
    for name, cfg in sweep:
        t0 = time.perf_counter()
        if cfg["mode"] == "ref":
            bf = cache_obj["base_features"][str(cfg["base"])]
            Z_all_np = bf["Z_all"].numpy().astype(np.float64)
            Z_tax_np = bf["Z_tax"].numpy().astype(np.float64)
            dw_norm, db_norm = 0.0, 0.0
        else:
            bf = cache_obj["base_features"][str(cfg["base"])]
            W_new, b_new, Z_all_t, Z_tax_t = fit_head_correction(
                cache_obj=cache_obj, tau_vec=tau_vec, margin_vec=margin_vec,
                sup11_mask_np=sup11_mask_np, cfg=cfg, device=device,
            )
            dw_norm = float(torch.linalg.norm(W_new - bf["W0"]).item())
            db_norm = float(torch.linalg.norm(b_new - bf["b0"]).item())
            Z_all_np = Z_all_t.numpy().astype(np.float64)
            Z_tax_np = Z_tax_t.numpy().astype(np.float64)

        res = evaluate_head_dev(name=name, cfg=cfg, cache_obj=cache_obj, Z_all=Z_all_np, Z_tax=Z_tax_np, policy=policy, temperature=1.0)
        res["dw_norm"] = round(dw_norm, 4)
        res["db_norm"] = round(db_norm, 4)
        res["elapsed_s"] = round(time.perf_counter() - t0, 2)
        dd, ddn, nd, rc, rn = res["dom_dev"], res["dom_dev_noisy"], res["neg_dev"], res["tax_exp_dev"], res["tax_exp_dev_noisy"]
        print(
            f"[w30 {name:16s} ({res['elapsed_s']:4.1f}s)] qual={str(res['qualifies_dev']):5s} uns={res['total_dev_unsafe']} "
            f"rpo={res['bit_rpo']} neg={nd['low_conf_rate']:.3f}({nd['max_sup12_prob']:.3f}) "
            f"dom={dd['accuracy']:.4f}/D={dd['correct_intent_draft_rate']:.3f}(w={dd['wrong_intent_drafts']}) "
            f"ddnD={ddn['correct_intent_draft_rate']:.3f} ece={dd['ece']:.4f} "
            f"taxD={rc['sup11_correct_draft']}/{rc['sup11_n']}(w={rc['sup11_wrong_draft']}) "
            f"taxE={rc['esc_escalated']}/{rc['esc_n']} nNegLC={rc['neg_low_conf']}/{rc['neg_n']} "
            f"nsyUns={rn['total_unsafe']} ||dW||={dw_norm:.3f},||db||={db_norm:.3f} util={res['dev_utility_score']:.4f}",
            flush=True,
        )
        results.append(res)

    (DEFAULT_EXP_DIR / "wave30_head_results.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
