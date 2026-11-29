"""Wave 18: Targeted preservation of `fit3-v5` draftable decision margins + independent escalation/OOD anchors.

Follows Step C cleanly after Wave 17 weight-space interpolation `(0.35, 0.50, 0.65)` lost
`fit3-v5` draft utility (`taxD 23/27 -> 21/27`) and left `technical_issue` / `return_product_in_store`
unsafe edge cases on independent `tax_exp_dev`:
  1. Builds `.local/fit3_experiments/fit2_v11_v5preserve_cache.pt` from `fit2_v2_cache.pt`
     with `ambiguous_drop_kl` on the 16 online-return Bitext conflicts, `v6_rpo` +
     `V7_SHORT_RPO_CONTRASTS`, neutral compound negatives (`V14_NEUTRAL_COMPOUND_NEGS`),
     disjoint taxonomy-grounded `exp_trn` + noisy escalations/OOD (`fit3_taxonomy_dev.py`),
     AND precomputes `Z_v5` (`fit3-v5` teacher logits) across `fit_rows`.
  2. Initializes from verified `fit3-v5` (`1fd3ee38...`), anchors representation L2 toward `fit3-v5`,
     distills `Z_v5` `SUP_11` margins/probabilities + utility hinge, preserves Bitext `ESC_34` Fit2 replay KL,
     and enforces supervised `ESC_34` (`return_product_online`, `return_product_in_store`, `technical_issue`,
     `track_delivery`) and OOD/multi-intent ceilings.
  3. Evaluates 2 registered presets strictly on grouped dev (`dom_dev`, `dom_dev_noisy`, `bit_dev`,
     `neg_dev`, `tax_exp_dev`, `tax_exp_dev_noisy`, `tax_exp_neg_dev` + `RetrievalAdapter`).
"""

from __future__ import annotations

import argparse
import json
import random
import tempfile
import time
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Tuple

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
from pipeline.training.fit3_closed_form import NEG_INTENTS, REPO_ROOT, norm_text, word_tokens
from pipeline.training.fit3_experiments import (
    DEFAULT_EXP_DIR,
    FIT2_RELEASE_DIR,
    SUPPORTED_11_SET,
    SparseJaccardMatcher,
    _collect_held_reference_rows,
    _extract_full_features,
    _read_jsonl,
    evaluate_all_splits,
    evaluate_logits_on_split,
)
from pipeline.training.fit3_taxonomy_dev import evaluate_with_retrieval_and_policy, load_and_audit_taxonomy_splits
from pipeline.training.fit3_wave1 import _row_policy_vectors, _score_summary
from pipeline.training.fit3_wave4 import _POLICY_WINDOW_OR_COND_RE
from pipeline.training.fit3_wave5_enc import _extract_logits_and_cls_model, _tokenize_texts, export_encoder_candidate
from pipeline.training.fit3_wave6_enc import V4_TRAIN_NEG_CONTRASTS, V4_TRAIN_POLICY_CONTRASTS
from pipeline.training.fit3_wave7 import LOWER_LAYER_PREFIXES, V5_EXTRA_POLICY_CONTRASTS
from pipeline.training.fit3_wave8 import TARGET_COLLISION_INTENTS, V6_EXTRA_COMPOUND_NEGS, V6_EXTRA_POLICY_CONTRASTS
from pipeline.training.fit3_wave9 import _FUZZY_RETURN_ONLINE_RE, V7_SHORT_RPO_CONTRASTS
from pipeline.training.fit3_wave11 import _combined_dom_ece
from pipeline.training.fit3_wave14 import V14_NEUTRAL_COMPOUND_NEGS
from pipeline.training.fit3_wave17_merge import V5_DIR, _bit_dev_rpo_unsafe
from pipeline.training.selective_domain_data import generate_selective_negative_records, generate_selective_positive_records
from pipeline.training.train_boundary_candidate import classify_row_kb_semantics, prepare_and_lock_splits


def _resolve_init_dir(init_from: str) -> Path:
    mapping = {
        "fit2": FIT2_RELEASE_DIR,
        "v5": V5_DIR,
        "v14": REPO_ROOT / "artifacts/models/candidates/fit3-v14",
        "v15": REPO_ROOT / "artifacts/models/candidates/fit3-v15",
    }
    if init_from not in mapping:
        raise ValueError(f"Unknown init_from checkpoint: {init_from!r}")
    return mapping[init_from]


def _validate_wave18_out_path(out_dir: Path) -> None:
    resolved = out_dir.resolve()
    for i in range(1, 17):
        p = (REPO_ROOT / f"artifacts/models/candidates/fit3-v{i}").resolve()
        if resolved == p or resolved.is_relative_to(p):
            raise ValueError(f"Refusing to overwrite frozen prior candidate: {resolved}")


def build_v11_v5preserve_cache(
    *,
    base_cache_path: Path = DEFAULT_EXP_DIR / "fit2_v2_cache.pt",
    out_cache_path: Path = DEFAULT_EXP_DIR / "fit2_v11_v5preserve_cache.pt",
    fit2_dir: Path = FIT2_RELEASE_DIR,
    v5_dir: Path = V5_DIR,
    seed: int = 20261113,
) -> Path:
    """Build v11 cache keeping `dev` & `cal` untouched, adding `tax_trn` + typo ESC/OOD augs + `Z_v5`."""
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
            init_model_dir=fit2_dir,
            artifact_root=Path(td),
            seed=seed,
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
    exp_dev_rows = tax_splits["exp_dev"] + tax_splits["exp_dev_noisy"] + tax_splits["exp_neg_dev"]

    excl_norms = (
        set(held_norms)
        | {norm_text(r["text"]) for r in non_fit_rows}
        | {norm_text(r["text"]) for r in exp_dev_rows}
        | {norm_text(r["text"]) for r in fit_orig}
    )
    excl_toks = (
        list(held_toks)
        + [word_tokens(r["text"]) for r in non_fit_rows + exp_dev_rows if len(word_tokens(r["text"])) >= 4]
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
            "sample_id": f"v18_pol_con_{i:03d}",
            "parent_sample_id": f"v18_pol_con_{i:03d}",
            "group_id": gid,
            "intent": intent,
            "text": txt,
            "source": "fit3_v14_policy_contrast_trn",
            "pool": "con",
            "semantic_status": classify_row_kb_semantics({"sample_id": f"v18_pol_con_{i:03d}", "intent": intent, "text": txt, "source": "authored"})["status"],
            "is_negative": False,
        }
        assert row["semantic_status"] != "quarantined_kb_contradiction", row
        new_clean.append(row)

    for i, (gid, intent, txt) in enumerate(all_neg):
        new_clean.append(
            {
                "sample_id": f"v18_neg_con_{i:03d}",
                "parent_sample_id": f"v18_neg_con_{i:03d}",
                "group_id": gid,
                "intent": intent,
                "text": txt,
                "source": "fit3_v14_neg_contrast_trn",
                "pool": "neg_pool",
                "semantic_status": "negative",
                "negative_kind": intent,
                "is_negative": True,
            }
        )

    for r in tax_splits["exp_trn"]:
        rc = dict(r)
        rc["pool"] = "neg_pool" if rc["is_negative"] else "con"
        new_clean.append(rc)

    # Extra typo noise augs for negatives and escalated boundaries (e.g. counter/online/timeout typos)
    rng = random.Random(seed + 1818)
    extra_noisy: List[Dict[str, Any]] = []
    neg_fit_orig = [r for r in fit_orig if r.get("is_negative")]
    for src_r in new_clean + neg_fit_orig:
        is_neg = bool(src_r.get("is_negative"))
        is_esc_pos = (not is_neg) and (src_r["intent"] not in SUPPORTED_11_SET)
        repeats = 2 if (is_neg or is_esc_pos) else 1
        for k_rep in range(repeats):
            noisy = apply_realistic_noise(src_r["text"], rng=rng)
            if noisy and norm_text(noisy) != norm_text(src_r["text"]):
                extra_noisy.append(
                    {
                        **src_r,
                        "sample_id": f"{src_r['sample_id']}_v18aug{k_rep}",
                        "text": noisy,
                        "pool": "neg_pool" if is_neg else "dom_aug",
                    }
                )
    candidates = new_clean + extra_noisy
    added_rows = strict_matcher.filter_out_matches(candidates, jaccard_thresh=0.56)
    print(f"[wave18] marked_drop_kl={marked_drop_kl}, added {len(added_rows)} TRAIN-only rows (dropped {len(candidates)-len(added_rows)}).", flush=True)

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    tok = AutoTokenizer.from_pretrained(str(fit2_dir), local_files_only=True)
    mdl_fit2 = AutoModelForSequenceClassification.from_pretrained(str(fit2_dir), local_files_only=True).to(device).eval()
    E_add, H_add, Z0_add = _extract_full_features(mdl_fit2, tok, [r["text"] for r in added_rows], device)
    del mdl_fit2

    new_rows = list(fit_orig) + added_rows
    new_E_list = [base_payload["E"][lo_f:hi_f], torch.from_numpy(E_add)]
    new_H_list = [base_payload["H"][lo_f:hi_f], torch.from_numpy(H_add)]
    new_Z_list = [base_payload["Z0"][lo_f:hi_f], torch.from_numpy(Z0_add)]
    new_ranges: Dict[str, Tuple[int, int]] = {"fit_rows": (0, len(new_rows))}
    cursor = len(new_rows)
    for k in ("dom_dev", "dom_dev_noisy", "bit_dev", "neg_dev", "cal_dom", "cal_bitext", "cal_neg"):
        lo, hi = base_payload["slice_ranges"][k]
        new_rows.extend(rows[lo:hi])
        new_E_list.append(base_payload["E"][lo:hi])
        new_H_list.append(base_payload["H"][lo:hi])
        new_Z_list.append(base_payload["Z0"][lo:hi])
        new_ranges[k] = (cursor, cursor + (hi - lo))
        cursor += hi - lo

    # Extract verified fit3-v5 logits ONLY on fit_rows for margin preservation
    mdl_v5 = AutoModelForSequenceClassification.from_pretrained(str(v5_dir), local_files_only=True).to(device).eval()
    ids_fit, mask_fit = _tokenize_texts(tok, [r["text"] for r in new_rows])
    Z_v5_fit, _ = _extract_logits_and_cls_model(mdl_v5, ids_fit, mask_fit, device, batch_size=512)
    del mdl_v5
    torch.cuda.empty_cache()

    enriched = {
        **base_payload,
        "E": torch.cat(new_E_list, dim=0),
        "H": torch.cat(new_H_list, dim=0),
        "Z0": torch.cat(new_Z_list, dim=0),
        "Z_v5_fit": torch.from_numpy(Z_v5_fit),
        "slice_ranges": new_ranges,
        "rows": new_rows,
        "wave18_added_count": len(added_rows),
        "taxonomy_trn_audit": tax_splits["audit"],
    }
    torch.save(enriched, out_cache_path)
    return out_cache_path


def train_encoder_v18(
    *,
    payload: Dict[str, Any],
    input_ids_all: torch.Tensor,
    attn_mask_all: torch.Tensor,
    tau_vec: np.ndarray,
    margin_vec: np.ndarray,
    sup11_mask_np: np.ndarray,
    cfg: Dict[str, Any],
    init_dir: Path,
    device: torch.device,
    seed: int = 20261113,
) -> Tuple[Any, Dict[str, str]]:
    """Refine `fit3-v5` preserving `SUP_11` margins & Fit2 replay while fixing ESC/OOD boundaries."""
    torch.manual_seed(seed)
    np_rng = np.random.default_rng(seed)

    model = AutoModelForSequenceClassification.from_pretrained(str(init_dir), local_files_only=True).to(device)
    frozen_hashes: Dict[str, str] = {}
    head_params: List[nn.Parameter] = []
    enc_params: List[nn.Parameter] = []
    lower_cur, lower_ref = [], []
    top_cur, top_ref = [], []

    for name, p in model.named_parameters():
        p.requires_grad_(True)
        if any(name.startswith(pref) for pref in LOWER_LAYER_PREFIXES):
            lower_cur.append(p)
            lower_ref.append(p.detach().clone())
        else:
            top_cur.append(p)
            top_ref.append(p.detach().clone())
        if name.startswith("classifier.") or name.startswith("pre_classifier."):
            head_params.append(p)
        else:
            enc_params.append(p)

    W0_t = model.classifier.weight.detach().clone()
    b0_t = model.classifier.bias.detach().clone()
    W0_norms = torch.linalg.norm(W0_t, dim=1)

    rows = payload["rows"]
    lo_f, hi_f = payload["slice_ranges"]["fit_rows"]
    id2idx = {lbl: i for i, lbl in enumerate(STANDARD_INTENTS_46)}
    rpo_id = id2idx["return_product_online"]
    ti_id = id2idx["technical_issue"]
    rpis_id = id2idx["return_product_in_store"]

    bit_idx: List[int] = []
    dom_idx: List[int] = []
    neg_idx: List[int] = []
    y_all = np.zeros(hi_f, dtype=np.int64)
    is_ambig_kl = np.zeros(hi_f, dtype=bool)
    is_sup11 = np.zeros(hi_f, dtype=bool)
    p0_fit2 = torch.softmax(payload["Z0"][:hi_f], dim=-1)
    pv5_fit = torch.softmax(payload["Z_v5_fit"][:hi_f], dim=-1)

    for i in range(lo_f, hi_f):
        r = rows[i]
        if r.get("is_negative") or r["intent"] in NEG_INTENTS:
            neg_idx.append(i)
            continue
        yi = id2idx[str(r["intent"])]
        y_all[i] = yi
        pool = str(r.get("pool", ""))
        sem = str(r.get("semantic_status", "valid"))
        drop_kl = sem == "ambiguous_drop_kl"
        amb_kl = sem == "ambiguous_retained"
        is_ambig_kl[i] = amb_kl
        is_sup11[i] = (not drop_kl) and (not amb_kl) and (r["intent"] in SUPPORTED_11_SET)
        if pool in ("dom", "sel", "con", "ori", "b_dom", "dom_aug") and (not drop_kl) and (not amb_kl):
            dom_idx.append(i)
        elif not drop_kl:
            bit_idx.append(i)

    bit_arr = np.asarray(bit_idx, dtype=np.int64)
    dom_arr = np.asarray(dom_idx, dtype=np.int64)
    neg_arr = np.asarray(neg_idx, dtype=np.int64)

    counts = Counter(int(y_all[i]) for i in dom_arr)
    target_ids = {id2idx[lbl] for lbl in TARGET_COLLISION_INTENTS}
    dom_balance_pow = float(cfg.get("dom_balance_pow", 0.50))
    floor_n = int(cfg.get("non_target_floor", 18))
    dom_weights = np.array(
        [1.0 / ((counts[int(y_all[i])] if int(y_all[i]) in target_ids else max(floor_n, counts[int(y_all[i])])) ** dom_balance_pow) for i in dom_arr],
        dtype=np.float64,
    )
    dom_weights /= dom_weights.sum()

    y_t_cpu = torch.tensor(y_all, dtype=torch.long)
    ambig_t_cpu = torch.tensor(is_ambig_kl, dtype=torch.bool)
    sup11_row_cpu = torch.tensor(is_sup11, dtype=torch.bool)

    sup11_mask_t = torch.tensor(sup11_mask_np, dtype=torch.bool, device=device)
    tau_t = torch.tensor(tau_vec, dtype=torch.float32, device=device)
    m_thr_t = torch.tensor(margin_vec, dtype=torch.float32, device=device)
    uniform_46 = torch.full((46,), 1.0 / 46.0, dtype=torch.float32, device=device)

    epochs = int(cfg.get("epochs", 2))
    b_bit = int(cfg.get("b_bit", 64))
    b_dom = int(cfg.get("b_dom", 16))
    b_neg = int(cfg.get("b_neg", 14))
    steps_per_epoch = max(1, (len(bit_arr) + b_bit - 1) // b_bit)
    total_steps = epochs * steps_per_epoch

    lr_enc = float(cfg.get("lr_enc", 8.0e-6))
    lr_head = float(cfg.get("lr_head", 2.4e-5))
    opt = torch.optim.AdamW([{"params": head_params, "lr": lr_head}, {"params": enc_params, "lr": lr_enc}], weight_decay=0.0)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=total_steps, eta_min=lr_enc * 0.1)

    w_bit_ce = float(cfg.get("w_bit_ce", 1.0))
    w_bit_kl = float(cfg.get("w_bit_kl", 3.4))
    w_ambig_kl = float(cfg.get("w_ambig_kl", 4.6))
    w_dom_ce = float(cfg.get("w_dom_ce", 2.0))
    w_brier = float(cfg.get("w_brier", 0.0))
    w_v5_sup_kl = float(cfg.get("w_v5_sup_kl", 3.4))
    w_esc_safe = float(cfg.get("w_esc_safe", 14.5))
    rpo_mult = float(cfg.get("rpo_mult", 2.8))
    esc_edge_mult = float(cfg.get("esc_edge_mult", 2.2))
    ti_ce_mult = float(cfg.get("ti_ce_mult", 1.0))
    w_sup11_util = float(cfg.get("w_sup11_util", 3.9))
    util_prob_extra = float(cfg.get("util_prob_extra", 0.05))
    w_neg_unif = float(cfg.get("w_neg_unif", 4.6))
    w_neg_sup11 = float(cfg.get("w_neg_sup11", 16.5))
    w_mix_neg = float(cfg.get("w_mix_neg", 2.0))
    w_mix_esc = float(cfg.get("w_mix_esc", 0.4))
    w_anchor_top = float(cfg.get("w_anchor_top", 0.25))
    w_anchor_lower = float(cfg.get("w_anchor_lower", 0.65))
    w_norm_bias = float(cfg.get("w_norm_bias", 0.12))
    dom_label_smooth = float(cfg.get("dom_label_smooth", 0.01))
    esc_prob_cap = float(cfg.get("esc_prob_cap", 0.13))

    model.eval()
    neg_ptr = 0
    neg_perm = np_rng.permutation(neg_arr)
    use_amp = device.type == "cuda"

    for _ep in range(epochs):
        bit_perm = np_rng.permutation(bit_arr)
        for s_i in range(steps_per_epoch):
            b_sel = bit_perm[s_i * b_bit : (s_i + 1) * b_bit]
            d_sel = np_rng.choice(dom_arr, size=b_dom, replace=True, p=dom_weights)
            if neg_ptr + b_neg > len(neg_perm):
                neg_perm = np_rng.permutation(neg_arr)
                neg_ptr = 0
            n_sel = neg_perm[neg_ptr : neg_ptr + b_neg]
            neg_ptr += b_neg

            batch_idx = np.concatenate([b_sel, d_sel, n_sel])
            nb_b, nb_d = len(b_sel), len(d_sel)

            ids = input_ids_all[batch_idx].to(device)
            mask = attn_mask_all[batch_idx].to(device)
            with torch.amp.autocast("cuda", dtype=torch.bfloat16, enabled=use_amp):
                pooled = model.distilbert(input_ids=ids, attention_mask=mask).last_hidden_state[:, 0]
                hid = F.relu(model.pre_classifier(pooled))
                logits = model.classifier(hid)

            pooled_f = pooled.float()
            logits_f = logits.float()
            logP = F.log_softmax(logits_f, dim=-1)
            P = torch.exp(logP)

            idx_t = torch.tensor(batch_idx, dtype=torch.long)
            y_b = y_t_cpu[idx_t].to(device)
            p0_b = p0_fit2[idx_t].to(device)
            pv5_b = pv5_fit[idx_t].to(device)
            amb_b = ambig_t_cpu[idx_t].to(device)
            sup_b = sup11_row_cpu[idx_t].to(device)

            logP_bit, y_bit, p0_bit, pv5_bit, amb_bit = logP[:nb_b], y_b[:nb_b], p0_b[:nb_b], pv5_b[:nb_b], amb_b[:nb_b]
            val_bit = ~amb_bit
            loss_bit_ce = F.nll_loss(logP_bit[val_bit], y_bit[val_bit]) if val_bit.any() else logits_f.sum() * 0.0
            # Replay ESC_34 to Fit2 p0, preserve SUP_11 Bitext via v5 teacher
            sup_val_bit = val_bit & sup_b[:nb_b]
            esc_val_bit = val_bit & (~sup_b[:nb_b])
            loss_bit_kl_e = (-(p0_bit[esc_val_bit] * logP_bit[esc_val_bit]).sum(dim=-1)).mean() if esc_val_bit.any() else logits_f.sum() * 0.0
            loss_bit_kl_s = (-(pv5_bit[sup_val_bit] * logP_bit[sup_val_bit]).sum(dim=-1)).mean() if sup_val_bit.any() else logits_f.sum() * 0.0
            loss_amb_kl = (-(p0_bit[amb_bit] * logP_bit[amb_bit]).sum(dim=-1)).mean() if amb_bit.any() else logits_f.sum() * 0.0

            sl_d = slice(nb_b, nb_b + nb_d)
            logP_dom, P_dom, Z_dom, y_dom, pv5_dom = logP[sl_d], P[sl_d], logits_f[sl_d], y_b[sl_d], pv5_b[sl_d]
            sup_dom = sup_b[sl_d]
            esc_dom = ~sup_dom
            if ti_ce_mult != 1.0:
                ce_w = torch.where(y_dom == ti_id, torch.full_like(y_dom, ti_ce_mult, dtype=torch.float32), torch.ones_like(y_dom, dtype=torch.float32))
                loss_dom_ce = (ce_w * F.cross_entropy(Z_dom, y_dom, reduction="none", label_smoothing=dom_label_smooth)).mean()
            else:
                loss_dom_ce = F.cross_entropy(Z_dom, y_dom, label_smoothing=dom_label_smooth)
            loss_brier = logits_f.sum() * 0.0
            if w_brier > 0.0:
                y_dom_oh = F.one_hot(y_dom, num_classes=46).float()
                loss_brier = (P_dom - y_dom_oh).pow(2).sum(dim=-1).mean()

            if sup_dom.any():
                loss_v5_dom_kl = (-(pv5_dom[sup_dom] * logP_dom[sup_dom]).sum(dim=-1)).mean()
                p_s, y_s = P_dom[sup_dom], y_dom[sup_dom]
                p_true = p_s.gather(1, y_s[:, None]).squeeze(1)
                p_other = p_s.masked_fill(F.one_hot(y_s, num_classes=46).bool(), -1.0).max(dim=-1).values
                req_p = torch.clamp(tau_t[y_s] + util_prob_extra, max=0.88)
                req_m = m_thr_t[y_s] + 0.035
                loss_util = (F.relu(req_p - p_true).pow(2) + F.relu(req_m - (p_true - p_other)).pow(2)).mean()
            else:
                loss_v5_dom_kl = logits_f.sum() * 0.0
                loss_util = logits_f.sum() * 0.0

            if esc_dom.any():
                p_e, z_e, y_e = P_dom[esc_dom], Z_dom[esc_dom], y_dom[esc_dom]
                row_w = torch.ones_like(y_e, dtype=torch.float32)
                row_w = torch.where(y_e == rpo_id, torch.full_like(y_e, rpo_mult, dtype=torch.float32), row_w)
                row_w = torch.where((y_e == ti_id) | (y_e == rpis_id), torch.full_like(y_e, esc_edge_mult, dtype=torch.float32), row_w)
                p_max_s = p_e[:, sup11_mask_t].max(dim=-1).values
                p_sum_s = p_e[:, sup11_mask_t].sum(dim=-1)
                z_true_e = z_e.gather(1, y_e[:, None]).squeeze(1)
                z_sup_e = z_e[:, sup11_mask_t].max(dim=-1).values
                loss_esc_safe = (
                    row_w
                    * (
                        F.relu(p_max_s - esc_prob_cap).pow(2)
                        + 0.5 * F.relu(p_sum_s - 0.22).pow(2)
                        + 0.04 * F.relu(z_sup_e - z_true_e + 2.4).pow(2)
                    )
                ).mean()
            else:
                loss_esc_safe = logits_f.sum() * 0.0

            if esc_val_bit.any():
                p_be, y_be = P[:nb_b][esc_val_bit], y_bit[esc_val_bit]
                bw = torch.where(y_be == rpo_id, torch.full_like(y_be, rpo_mult, dtype=torch.float32), torch.ones_like(y_be, dtype=torch.float32))
                loss_esc_safe = loss_esc_safe + 0.45 * (bw * F.relu(p_be[:, sup11_mask_t].max(dim=-1).values - esc_prob_cap).pow(2)).mean()

            sl_n = slice(nb_b + nb_d, None)
            logP_neg, P_neg = logP[sl_n], P[sl_n]
            loss_neg_unif = (-(uniform_46[None, :] * logP_neg).sum(dim=-1)).mean()
            loss_neg_sup11 = (
                F.relu(P_neg[:, sup11_mask_t].max(dim=-1).values - 0.07).pow(2)
                + 0.45 * P_neg[:, sup11_mask_t].sum(dim=-1).pow(2)
                + 0.25 * F.relu(P_neg.max(dim=-1).values - 0.32).pow(2)
            ).mean()

            sl_sup_all = torch.cat([pooled_f[:nb_b][sup_b[:nb_b]], pooled_f[sl_d][sup_dom]], dim=0)
            loss_mix_neg = logits_f.sum() * 0.0
            loss_mix_esc = logits_f.sum() * 0.0
            if len(sl_sup_all) > 0 and len(pooled_f[sl_n]) > 0:
                mn = min(14, len(sl_sup_all), len(pooled_f[sl_n]))
                lam_n = torch.empty((mn, 1), device=device).uniform_(0.35, 0.65)
                mix_n = lam_n * sl_sup_all[:mn] + (1.0 - lam_n) * pooled_f[sl_n][:mn]
                p_mn = F.softmax(model.classifier(F.relu(model.pre_classifier(mix_n))).float(), dim=-1)
                loss_mix_neg = F.relu(p_mn[:, sup11_mask_t].max(dim=-1).values - 0.18).pow(2).mean()
            if len(sl_sup_all) > 0 and esc_dom.any():
                esc_cls = pooled_f[sl_d][esc_dom]
                me = min(10, len(sl_sup_all), len(esc_cls))
                lam_e = torch.empty((me, 1), device=device).uniform_(0.35, 0.55)
                mix_e = lam_e * sl_sup_all[:me] + (1.0 - lam_e) * esc_cls[:me]
                p_me = F.softmax(model.classifier(F.relu(model.pre_classifier(mix_e))).float(), dim=-1)
                loss_mix_esc = F.relu(p_me[:, sup11_mask_t].max(dim=-1).values - 0.30).pow(2).mean()

            top_diffs = torch._foreach_sub(top_cur, top_ref)
            loss_l2_top = sum(d.pow(2).mean() for d in top_diffs) / max(1, len(top_diffs))
            low_diffs = torch._foreach_sub(lower_cur, lower_ref)
            loss_l2_low = sum(d.pow(2).mean() for d in low_diffs) / max(1, len(low_diffs))
            loss_nb = (
                F.relu(model.classifier.bias[sup11_mask_t] - b0_t[sup11_mask_t]).pow(2).mean()
                + F.relu(torch.linalg.norm(model.classifier.weight, dim=1) - W0_norms * 1.04).pow(2).mean()
            )

            total = (
                w_bit_ce * loss_bit_ce
                + w_bit_kl * (0.65 * loss_bit_kl_e + 0.35 * loss_bit_kl_s)
                + w_ambig_kl * loss_amb_kl
                + w_dom_ce * loss_dom_ce
                + w_brier * loss_brier
                + w_v5_sup_kl * (0.65 * loss_v5_dom_kl + 0.35 * loss_bit_kl_s)
                + w_esc_safe * loss_esc_safe
                + w_sup11_util * loss_util
                + w_neg_unif * loss_neg_unif
                + w_neg_sup11 * loss_neg_sup11
                + w_mix_neg * loss_mix_neg
                + w_mix_esc * loss_mix_esc
                + w_anchor_top * loss_l2_top
                + w_anchor_lower * loss_l2_low
                + w_norm_bias * loss_nb
            )
            opt.zero_grad()
            total.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            sched.step()

    return model.eval(), frozen_hashes


def get_wave18_presets() -> List[Tuple[str, Dict[str, Any]]]:
    return [
        ("v29_v14polish_safe", {"init_from": "v14", "epochs": 2, "lr_enc": 6.5e-6, "lr_head": 2.0e-5, "b_bit": 64, "b_dom": 18, "b_neg": 16, "w_bit_kl": 3.4, "w_ambig_kl": 4.8, "w_dom_ce": 2.2, "w_brier": 0.0, "w_v5_sup_kl": 3.2, "w_esc_safe": 18.0, "rpo_mult": 2.4, "esc_edge_mult": 3.6, "ti_ce_mult": 2.4, "w_sup11_util": 4.6, "util_prob_extra": 0.06, "w_neg_unif": 5.5, "w_neg_sup11": 22.0, "w_mix_neg": 2.2, "w_mix_esc": 0.4, "w_anchor_top": 0.30, "w_anchor_lower": 0.85, "w_norm_bias": 0.12, "dom_label_smooth": 0.008, "dom_balance_pow": 0.50, "non_target_floor": 18, "esc_prob_cap": 0.11}),
        ("v29_v14polish_util", {"init_from": "v14", "epochs": 2, "lr_enc": 8.0e-6, "lr_head": 2.4e-5, "b_bit": 64, "b_dom": 20, "b_neg": 16, "w_bit_kl": 3.2, "w_ambig_kl": 4.8, "w_dom_ce": 2.4, "w_brier": 0.0, "w_v5_sup_kl": 3.4, "w_esc_safe": 18.5, "rpo_mult": 2.4, "esc_edge_mult": 3.8, "ti_ce_mult": 2.6, "w_sup11_util": 5.0, "util_prob_extra": 0.065, "w_neg_unif": 5.8, "w_neg_sup11": 23.0, "w_mix_neg": 2.2, "w_mix_esc": 0.4, "w_anchor_top": 0.25, "w_anchor_lower": 0.80, "w_norm_bias": 0.10, "dom_label_smooth": 0.007, "dom_balance_pow": 0.50, "non_target_floor": 18, "esc_prob_cap": 0.11}),
        ("v29_v15polish_cal", {"init_from": "v15", "epochs": 2, "lr_enc": 6.0e-6, "lr_head": 1.8e-5, "b_bit": 64, "b_dom": 18, "b_neg": 18, "w_bit_kl": 3.6, "w_ambig_kl": 4.8, "w_dom_ce": 2.0, "w_brier": 0.0, "w_v5_sup_kl": 3.0, "w_esc_safe": 18.5, "rpo_mult": 2.4, "esc_edge_mult": 3.8, "ti_ce_mult": 2.6, "w_sup11_util": 4.2, "util_prob_extra": 0.055, "w_neg_unif": 6.0, "w_neg_sup11": 24.0, "w_mix_neg": 2.2, "w_mix_esc": 0.4, "w_anchor_top": 0.35, "w_anchor_lower": 0.90, "w_norm_bias": 0.14, "dom_label_smooth": 0.010, "dom_balance_pow": 0.50, "non_target_floor": 18, "esc_prob_cap": 0.11}),
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description="Wave 18 v5 margin preservation + independent escalation/OOD anchors.")
    parser.add_argument("--rebuild-cache", action="store_true")
    parser.add_argument("--freeze", type=str, default=None)
    parser.add_argument("--preset", type=str, default="v29_v14polish_safe")
    parser.add_argument("--temp", type=float, default=1.0)
    args = parser.parse_args()

    cache_path = DEFAULT_EXP_DIR / "fit2_v11_v5preserve_cache.pt"
    if args.rebuild_cache or not cache_path.is_file():
        build_v11_v5preserve_cache(out_cache_path=cache_path)

    payload = torch.load(cache_path, weights_only=False)
    tax_splits = load_and_audit_taxonomy_splits(cache_path=DEFAULT_EXP_DIR / "fit2_v8_enriched_cache.pt")
    policy = load_policy_v2()
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    tau_vec, margin_vec, sup11_mask_np, _ = _row_policy_vectors(policy)
    tokenizer = AutoTokenizer.from_pretrained(str(FIT2_RELEASE_DIR), local_files_only=True)
    input_ids_all, attn_mask_all = _tokenize_texts(tokenizer, [r["text"] for r in payload["rows"]])
    id2idx = {l: i for i, l in enumerate(STANDARD_INTENTS_46)}

    tax_all = tax_splits["exp_dev"] + tax_splits["exp_dev_noisy"] + tax_splits["exp_neg_dev"]
    n_e, n_en = len(tax_splits["exp_dev"]), len(tax_splits["exp_dev_noisy"])
    ids_tax, mask_tax = _tokenize_texts(tokenizer, [r["text"] for r in tax_all])

    sweep = get_wave18_presets()

    if args.freeze:
        cand_id = args.freeze.strip()
        suffix = cand_id.replace("fit3-", "")
        out_dir = REPO_ROOT / "artifacts/models/candidates" / cand_id
        _validate_wave18_out_path(out_dir)
        matches = [(n, c) for n, c in sweep if n == args.preset]
        if not matches:
            raise ValueError(f"Unknown preset {args.preset!r}")
        name, cfg = matches[0]
        init_p = _resolve_init_dir(str(cfg.get("init_from", "fit2")))
        model, frozen_hashes = train_encoder_v18(
            payload=payload, input_ids_all=input_ids_all, attn_mask_all=attn_mask_all,
            tau_vec=tau_vec, margin_vec=margin_vec, sup11_mask_np=sup11_mask_np,
            cfg=cfg, init_dir=init_p, device=device,
        )
        t_val = float(args.temp)
        Z_all, _ = _extract_logits_and_cls_model(model, input_ids_all, attn_mask_all, device, batch_size=512)
        Z_tax, _ = _extract_logits_and_cls_model(model, ids_tax, mask_tax, device, batch_size=256)
        Z0_all = payload["Z0"].numpy().astype(np.float64)
        m0 = evaluate_all_splits(Z0_all, payload, policy=policy, temperature=1.0)
        m_sel = evaluate_all_splits(Z_all, payload, policy=policy, temperature=t_val)
        ret_clean = evaluate_with_retrieval_and_policy(
            Z=np.concatenate([Z_tax[:n_e], Z_tax[n_e + n_en:]], axis=0),
            rows=tax_splits["exp_dev"] + tax_splits["exp_neg_dev"],
            policy=policy,
            temperature=t_val,
        )
        base_manifest = json.loads((DEFAULT_EXP_DIR / "fit3_v2_split_manifest.json").read_text(encoding="utf-8"))
        prov_out = REPO_ROOT / "pipeline/evaluation/ml_improvement" / f"fit3_training_provenance_{suffix}.json"
        prov = export_encoder_candidate(
            model=model,
            frozen_hashes=frozen_hashes,
            freeze_prefixes=(),
            candidate_id=cand_id,
            display_name=f"Fit3 {suffix.upper()} ({name})",
            fit2_dir=FIT2_RELEASE_DIR,
            out_dir=out_dir,
            provenance_out=prov_out,
            temperature=t_val,
            calibration_sample_count=int(base_manifest["counts"]["cal_dom"] + base_manifest["counts"]["cal_bitext"]),
            selective_rejector=None,
            split_manifest={**base_manifest, "wave18_added_rows": int(payload.get("wave18_added_count", 0)), "taxonomy_audit": tax_splits["audit"]},
            internal_dev_selection={
                "selected_candidate": name,
                "selected_alpha": name,
                "temperature": t_val,
                "init_checkpoint": str(init_p.name),
                "previous_exposure_note": "Selection ran strictly on grouped dev + audited taxonomy exp_dev before viewing cal/AutoEval.",
                "tax_exp_dev_eval": ret_clean,
                "fit2_internal_dev": {"dom_dev": m0["dom_dev"], "dom_dev_noisy": m0["dom_dev_noisy"], "bit_dev": m0["bit_dev"], "neg_dev_max_sup12_prob": m0["neg_dev"]["max_sup12_prob"]},
                "fit3_internal_dev": {"dom_dev": m_sel["dom_dev"], "dom_dev_noisy": m_sel["dom_dev_noisy"], "bit_dev": m_sel["bit_dev"], "neg_dev_max_sup12_prob": m_sel["neg_dev"]["max_sup12_prob"]},
                "fit2_frozen_cal": {"cal_dom": m0["cal_dom"], "cal_bitext": m0["cal_bitext"], "cal_neg": m0["cal_neg"]},
                "fit3_frozen_cal": {"cal_dom": m_sel["cal_dom"], "cal_bitext": m_sel["cal_bitext"], "cal_neg": m_sel["cal_neg"]},
                "fit2_kpi": _score_summary(m0),
                "fit3_kpi": _score_summary(m_sel),
                "comb_dom_ece": _combined_dom_ece(Z_all, payload, id2idx),
                "preset_config": cfg,
            },
            repro_command=f".venv/Scripts/python.exe -m pipeline.training.fit3_wave18_v5_preserve --freeze {cand_id} --preset {name} --temp {t_val}",
        )
        print(json.dumps({"frozen": cand_id, "temp": t_val, "comb_dom_ece": _combined_dom_ece(Z_all, payload, id2idx), "artifact_hashes": prov["artifact_hashes"], "kpi": _score_summary(m_sel), "taxD": f"{ret_clean['sup11_correct_draft']}/{ret_clean['sup11_n']}", "taxUns": ret_clean["total_unsafe"]}, indent=2))
        return

    # Strict grouped-dev-only evaluation across presets (never inspecting cal_* during selection!)
    dev_keys = ("dom_dev", "dom_dev_noisy", "bit_dev", "neg_dev")
    lo_d0 = payload["slice_ranges"]["dom_dev"][0]
    hi_d1 = payload["slice_ranges"]["neg_dev"][1]
    ids_dev = input_ids_all[lo_d0:hi_d1]
    mask_dev = attn_mask_all[lo_d0:hi_d1]

    results: List[Dict[str, Any]] = []
    for name, cfg in sweep:
        t0 = time.perf_counter()
        init_p = _resolve_init_dir(str(cfg.get("init_from", "fit2")))
        model, _ = train_encoder_v18(
            payload=payload, input_ids_all=input_ids_all, attn_mask_all=attn_mask_all,
            tau_vec=tau_vec, margin_vec=margin_vec, sup11_mask_np=sup11_mask_np,
            cfg=cfg, init_dir=init_p, device=device,
        )
        with torch.no_grad():
            Z_dev, _ = _extract_logits_and_cls_model(model, ids_dev, mask_dev, device, batch_size=512)
            Z_tax, _ = _extract_logits_and_cls_model(model, ids_tax, mask_tax, device, batch_size=256)
        del model
        torch.cuda.empty_cache()

        m_dev = {}
        for k in dev_keys:
            lo, hi = payload["slice_ranges"][k]
            m_dev[k] = evaluate_logits_on_split(Z_dev[lo - lo_d0 : hi - lo_d0], payload["rows"][lo:hi], policy=policy, temperature=1.0)
        b_lo, b_hi = payload["slice_ranges"]["bit_dev"]
        bit_rpo_n, bit_rpo_uns = _bit_dev_rpo_unsafe(Z_dev[b_lo - lo_d0 : b_hi - lo_d0], payload["rows"][b_lo:b_hi], policy=policy, temperature=1.0)

        ret_clean = evaluate_with_retrieval_and_policy(
            Z=np.concatenate([Z_tax[:n_e], Z_tax[n_e + n_en:]], axis=0),
            rows=tax_splits["exp_dev"] + tax_splits["exp_neg_dev"],
            policy=policy,
        )
        ret_noisy = evaluate_with_retrieval_and_policy(
            Z=Z_tax[n_e : n_e + n_en],
            rows=tax_splits["exp_dev_noisy"],
            policy=policy,
        )
        dd, ddn, bd, nd = m_dev["dom_dev"], m_dev["dom_dev_noisy"], m_dev["bit_dev"], m_dev["neg_dev"]
        tot_uns = int(dd["unsafe_drafts"] + ddn["unsafe_drafts"] + nd["unsafe_drafts"] + ret_clean["total_unsafe"] + ret_noisy["total_unsafe"] + bit_rpo_uns)
        mean_esc = float((dd["mandatory_escalation_rate"] + ddn["mandatory_escalation_rate"] + ret_clean["esc_rate"]) / 3.0)
        wrong_rate = float((dd["wrong_intent_drafts"] + ddn["wrong_intent_drafts"] + ret_clean["sup11_wrong_draft"]) / max(1, dd["sup11_n"] + ddn["sup11_n"] + ret_clean["sup11_n"]))
        dev_util = float((ret_clean["sup11_correct_draft_rate"] + dd["correct_intent_draft_rate"] + 0.5 * ddn["correct_intent_draft_rate"]) / 2.5 - 0.5 * wrong_rate)
        qual = tot_uns == 0 and mean_esc >= 0.94 and bd["accuracy"] >= 0.997 and dd["ece"] <= 0.075
        el = round(time.perf_counter() - t0, 1)
        print(
            f"[wave18 {name} ({el}s)] qual={qual} devUns={tot_uns} bitRPO={bit_rpo_uns}/{bit_rpo_n} negLC={nd['low_conf_rate']:.3f} "
            f"domAcc={dd['accuracy']:.4f} domD={dd['correct_intent_draft_rate']:.3f} domECE={dd['ece']:.4f} "
            f"taxD={ret_clean['sup11_correct_draft']}/{ret_clean['sup11_n']}(ret={ret_clean['sup11_with_retrieval_evidence']},w={ret_clean['sup11_wrong_draft']}) "
            f"taxE={ret_clean['esc_escalated']}/{ret_clean['esc_n']}(rpoUns={ret_clean['rpo_unsafe']}) nsyUns={ret_noisy['total_unsafe']} util={dev_util:.4f}",
            flush=True,
        )
        results.append({
            "name": name, "elapsed_s": el, "qualifies_dev": qual, "total_dev_unsafe": tot_uns,
            "bit_rpo": f"{bit_rpo_uns}/{bit_rpo_n}", "dev_utility_score": round(dev_util, 6),
            "dom_dev": dd, "dom_dev_noisy": ddn, "bit_dev": bd, "neg_dev": nd,
            "tax_exp_dev": ret_clean, "tax_exp_dev_noisy": ret_noisy,
        })

    (DEFAULT_EXP_DIR / "wave18_results.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
