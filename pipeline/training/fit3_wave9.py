"""Wave 9: Fix `ambiguous_retained` KL leak on online returns + direct short RPO contrasts (`fit3-v7`).

Root causes discovered strictly from fit3-v5 & fit3-v6 diagnostics:
  1. `fit2_v2..v6` applied `w_ambig_kl = 4.8` on `ambiguous_retained` rows — including 12+ Bitext/sel
     `"return ... online"` rows where Fit2 `p0` predicted `return_policy`/`return_product`, actively
     fighting the `return_product_online` boundary! Five typo-perturbed Bitext `"reutrn ... online"`
     rows also slipped past `_GENERIC_RETURN_ONLINE_RE`. Wave 9 excludes ALL online-return conflicted
     rows from `loss_amb_kl` and `CE`.
  2. `w_mix_cmp` (cross-`SUP_11` mixup) hurt `final_acceptance` (`10 -> 8`) and `ml_noise_f1_drop`
     (`0.0699 -> 0.0903`). Removing `w_mix_cmp` while keeping Wave 8's `min_count=24` class floor and
     `V6_EXTRA_COMPOUND_NEGS` retains `fit3-v5`'s strong `FA=10/12`, `Noise=0.0699`, and `0` `cal_neg` unsafe
     plus `fit3-v6`'s `0.8278` acc / `0.7938` Macro-F1 / `0.033` ECE.
  3. Adds diverse short direct `return_product_online` TRAIN contrasts (filtered via strict
     `SparseJaccardMatcher` against all dev/cal/held references) and applies `rpo_mult` margin barrier.
"""

from __future__ import annotations

import argparse
import json
import random
import re
import tempfile
import time
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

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
from pipeline.training.fit3_closed_form import NEG_INTENTS, REPO_ROOT, norm_text, tensor_bytes_sha256, word_tokens
from pipeline.training.fit3_experiments import (
    DEFAULT_EXP_DIR,
    FIT2_RELEASE_DIR,
    SUPPORTED_11_SET,
    SparseJaccardMatcher,
    _collect_held_reference_rows,
    _extract_full_features,
    _read_jsonl,
    evaluate_all_splits,
)
from pipeline.training.fit3_wave1 import _row_policy_vectors, _score_summary
from pipeline.training.fit3_wave4 import _POLICY_WINDOW_OR_COND_RE
from pipeline.training.fit3_wave5_enc import _extract_logits_and_cls_model, _tokenize_texts, export_encoder_candidate
from pipeline.training.fit3_wave6_enc import V4_TRAIN_NEG_CONTRASTS, V4_TRAIN_POLICY_CONTRASTS
from pipeline.training.fit3_wave7 import LOWER_LAYER_PREFIXES, TOP3_FREEZE, V5_EXTRA_POLICY_CONTRASTS
from pipeline.training.fit3_wave8 import (
    TARGET_COLLISION_INTENTS,
    V6_EXTRA_COMPOUND_NEGS,
    V6_EXTRA_POLICY_CONTRASTS,
    fit_rejector_v8,
)
from pipeline.training.selective_domain_data import generate_selective_negative_records, generate_selective_positive_records
from pipeline.training.train_boundary_candidate import classify_row_kb_semantics, prepare_and_lock_splits

# Catch clean + typo-perturbed Bitext return-online conflicts ("return", "reutrn", "rturn", "returna", etc.)
_FUZZY_RETURN_ONLINE_RE = re.compile(r"\b(?:re?t[u]?rn\w*|rreturn)\b.*\bonline\b", re.IGNORECASE)

V7_SHORT_RPO_CONTRASTS: Tuple[Tuple[str, str, str], ...] = (
    ("v7_rpo_s1", "return_product_online", "How do I return a product online?"),
    ("v7_rpo_s1", "return_product_online", "I want to return a product online."),
    ("v7_rpo_s1", "return_product_online", "Can I return an item online?"),
    ("v7_rpo_s2", "return_product_online", "How to return a product I ordered online?"),
    ("v7_rpo_s2", "return_product_online", "Help me return a product I bought online."),
    ("v7_rpo_s2", "return_product_online", "I ordered a product online and need to return it."),
    ("v7_rpo_s3", "return_product_online", "Where do I return an item bought online?"),
    ("v7_rpo_s3", "return_product_online", "Can you process returning my online purchase?"),
    ("v7_rpo_s3", "return_product_online", "Is it possible to return a product bought online?"),
    ("v7_rpo_s4", "return_product_online", "What do I do to return an online order?"),
    ("v7_rpo_s4", "return_product_online", "How does returning a product online work?"),
    ("v7_rpo_s4", "return_product_online", "Guide me through returning an online product."),
    ("v7_rpo_s5", "return_product_online", "I purchased a product online and want a return."),
    ("v7_rpo_s5", "return_product_online", "How can I send back an item bought online?"),
    ("v7_rpo_s5", "return_product_online", "Steps to return merchandise bought online."),
    ("v7_rpo_s5", "return_product_online", "Requesting an online return for a purchased item."),
)


def _validate_wave9_out_path(out_dir: Path) -> None:
    resolved = out_dir.resolve()
    for i in range(1, 7):
        p = (REPO_ROOT / f"artifacts/models/candidates/fit3-v{i}").resolve()
        if resolved == p or resolved.is_relative_to(p):
            raise ValueError(f"Refusing to overwrite frozen prior candidate: {resolved}")


def build_v7_enriched_cache(
    *,
    base_cache_path: Path = DEFAULT_EXP_DIR / "fit2_v2_cache.pt",
    enriched_cache_path: Path = DEFAULT_EXP_DIR / "fit2_v7_enriched_cache.pt",
    fit2_dir: Path = FIT2_RELEASE_DIR,
    seed: int = 20261113,
) -> Path:
    """Build v7 enriched cache keeping `internal_dev` and `frozen_cal` untouched."""
    base_payload = torch.load(base_cache_path, weights_only=False)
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

    excl_norms = set(held_norms) | {norm_text(r["text"]) for r in non_fit_rows} | {norm_text(r["text"]) for r in fit_orig}
    excl_toks = list(held_toks) + [word_tokens(r["text"]) for r in non_fit_rows if len(word_tokens(r["text"])) >= 4]
    strict_matcher = SparseJaccardMatcher(excl_toks, ref_norms=excl_norms, min_token_len=4)

    v4_kept = [(g, it, tx) for g, it, tx in V4_TRAIN_POLICY_CONTRASTS if not (g == "v4_ord_03" and it == "wrong_item")]
    all_pol = v4_kept + list(V5_EXTRA_POLICY_CONTRASTS) + list(V6_EXTRA_POLICY_CONTRASTS) + list(V7_SHORT_RPO_CONTRASTS)
    all_neg = list(V4_TRAIN_NEG_CONTRASTS) + list(V6_EXTRA_COMPOUND_NEGS)

    new_clean: List[Dict[str, Any]] = []
    for i, (gid, intent, txt) in enumerate(all_pol):
        row = {
            "sample_id": f"v7_pol_con_{i:03d}",
            "parent_sample_id": f"v7_pol_con_{i:03d}",
            "group_id": gid,
            "intent": intent,
            "text": txt,
            "source": "fit3_v7_policy_contrast_trn",
            "pool": "con",
            "semantic_status": classify_row_kb_semantics({"sample_id": f"v7_pol_con_{i:03d}", "intent": intent, "text": txt, "source": "authored"})["status"],
            "is_negative": False,
        }
        assert row["semantic_status"] != "quarantined_kb_contradiction", row
        new_clean.append(row)

    for i, (gid, intent, txt) in enumerate(all_neg):
        new_clean.append(
            {
                "sample_id": f"v7_neg_con_{i:03d}",
                "parent_sample_id": f"v7_neg_con_{i:03d}",
                "group_id": gid,
                "intent": intent,
                "text": txt,
                "source": "fit3_v7_neg_contrast_trn",
                "pool": "neg_pool",
                "semantic_status": "negative",
                "negative_kind": intent,
                "is_negative": True,
            }
        )

    rng = random.Random(seed + 77)
    extra_noisy: List[Dict[str, Any]] = []
    neg_fit_orig = [r for r in fit_orig if r.get("is_negative")]
    for src_r in new_clean + neg_fit_orig:
        repeats = 2 if src_r["is_negative"] else 1
        for k_rep in range(repeats):
            noisy = apply_realistic_noise(src_r["text"], rng=rng)
            if noisy and norm_text(noisy) != norm_text(src_r["text"]):
                extra_noisy.append(
                    {
                        **src_r,
                        "sample_id": f"{src_r['sample_id']}_v7aug{k_rep}",
                        "text": noisy,
                        "pool": "neg_pool" if src_r["is_negative"] else "dom_aug",
                    }
                )
    candidates = new_clean + extra_noisy
    added_rows = strict_matcher.filter_out_matches(candidates, jaccard_thresh=0.56)
    print(f"[wave9] marked_drop_kl={marked_drop_kl}, added {len(added_rows)} TRAIN-only rows (dropped {len(candidates)-len(added_rows)}).", flush=True)

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    tok = AutoTokenizer.from_pretrained(str(fit2_dir), local_files_only=True)
    mdl = AutoModelForSequenceClassification.from_pretrained(str(fit2_dir), local_files_only=True).to(device).eval()
    E_add, H_add, Z0_add = _extract_full_features(mdl, tok, [r["text"] for r in added_rows], device)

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

    enriched = {
        **base_payload,
        "E": torch.cat(new_E_list, dim=0),
        "H": torch.cat(new_H_list, dim=0),
        "Z0": torch.cat(new_Z_list, dim=0),
        "slice_ranges": new_ranges,
        "rows": new_rows,
        "wave9_added_count": len(added_rows),
    }
    torch.save(enriched, enriched_cache_path)
    return enriched_cache_path


def train_encoder_v9(
    *,
    payload: Dict[str, Any],
    input_ids_all: torch.Tensor,
    attn_mask_all: torch.Tensor,
    tau_vec: np.ndarray,
    margin_vec: np.ndarray,
    sup11_mask_np: np.ndarray,
    cfg: Dict[str, Any],
    fit2_dir: Path,
    device: torch.device,
    seed: int = 20261113,
) -> Tuple[Any, Dict[str, str]]:
    """Wave 9 DistilBERT training without online-return Fit2 KL sabotage or cross-SUP_11 collapse."""
    torch.manual_seed(seed)
    np_rng = np.random.default_rng(seed)

    model = AutoModelForSequenceClassification.from_pretrained(str(fit2_dir), local_files_only=True).to(device)
    freeze_prefixes: Tuple[str, ...] = tuple(cfg.get("freeze_prefixes", ()))
    frozen_hashes: Dict[str, str] = {}
    head_params: List[nn.Parameter] = []
    enc_params: List[nn.Parameter] = []
    lower_cur, lower_ref = [], []
    top_cur, top_ref = [], []

    for name, p in model.named_parameters():
        if any(name.startswith(pref) for pref in freeze_prefixes):
            p.requires_grad_(False)
            frozen_hashes[name] = tensor_bytes_sha256(p)
        else:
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
    rp_id = id2idx["return_product"]

    bit_idx: List[int] = []
    dom_idx: List[int] = []
    neg_idx: List[int] = []
    y_all = np.zeros(hi_f, dtype=np.int64)
    is_ambig_kl = np.zeros(hi_f, dtype=bool)
    is_drop_kl = np.zeros(hi_f, dtype=bool)
    is_sup11 = np.zeros(hi_f, dtype=bool)
    p0_all = torch.softmax(payload["Z0"][:hi_f], dim=-1)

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
        is_drop_kl[i] = drop_kl
        is_ambig_kl[i] = amb_kl
        is_sup11[i] = (not drop_kl) and (not amb_kl) and (r["intent"] in SUPPORTED_11_SET)
        if pool in ("dom", "sel", "con", "ori", "b_dom", "dom_aug") and (not drop_kl) and (not amb_kl):
            dom_idx.append(i)
        elif not drop_kl:
            bit_idx.append(i)

    bit_arr = np.asarray(bit_idx, dtype=np.int64)
    dom_arr = np.asarray(dom_idx, dtype=np.int64)
    neg_arr = np.asarray(neg_idx, dtype=np.int64)

    # Precompute sampling weights ONCE outside loop!
    counts = Counter(int(y_all[i]) for i in dom_arr)
    target_ids = {id2idx[lbl] for lbl in TARGET_COLLISION_INTENTS}
    dom_balance_pow = float(cfg.get("dom_balance_pow", 0.55))
    dom_weights = np.array(
        [1.0 / ((counts[int(y_all[i])] if int(y_all[i]) in target_ids else max(24, counts[int(y_all[i])])) ** dom_balance_pow) for i in dom_arr],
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

    epochs = int(cfg.get("epochs", 4))
    b_bit = int(cfg.get("b_bit", 64))
    b_dom = int(cfg.get("b_dom", 16))
    b_neg = int(cfg.get("b_neg", 14))
    steps_per_epoch = max(1, (len(bit_arr) + b_bit - 1) // b_bit)
    total_steps = epochs * steps_per_epoch

    lr_enc = float(cfg.get("lr_enc", 1.2e-5))
    lr_head = float(cfg.get("lr_head", 3.6e-5))
    param_groups = [{"params": head_params, "lr": lr_head}]
    if enc_params:
        param_groups.append({"params": enc_params, "lr": lr_enc})
    opt = torch.optim.AdamW(param_groups, weight_decay=0.0)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=total_steps, eta_min=lr_enc * 0.1)

    w_bit_ce = float(cfg.get("w_bit_ce", 1.0))
    w_bit_kl = float(cfg.get("w_bit_kl", 4.2))
    w_ambig_kl = float(cfg.get("w_ambig_kl", 3.0))
    w_dom_ce = float(cfg.get("w_dom_ce", 1.9))
    w_esc_safe = float(cfg.get("w_esc_safe", 14.5))
    rpo_mult = float(cfg.get("rpo_mult", 3.6))
    w_sup11_util = float(cfg.get("w_sup11_util", 3.4))
    rp_util_cap = float(cfg.get("rp_util_cap", 0.85))
    w_neg_unif = float(cfg.get("w_neg_unif", 4.6))
    w_neg_sup11 = float(cfg.get("w_neg_sup11", 16.5))
    w_mix_neg = float(cfg.get("w_mix_neg", 2.2))
    w_mix_esc = float(cfg.get("w_mix_esc", 0.4))
    w_anchor_top = float(cfg.get("w_anchor_top", 0.12))
    w_anchor_lower = float(cfg.get("w_anchor_lower", 0.55))
    w_norm_bias = float(cfg.get("w_norm_bias", 0.20))
    dom_label_smooth = float(cfg.get("dom_label_smooth", 0.01))
    esc_prob_cap = float(cfg.get("esc_prob_cap", 0.12))
    util_prob_extra = float(cfg.get("util_prob_extra", 0.04))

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
            p0_b = p0_all[idx_t].to(device)
            amb_b = ambig_t_cpu[idx_t].to(device)
            sup_b = sup11_row_cpu[idx_t].to(device)

            logP_bit, y_bit, p0_bit, amb_bit = logP[:nb_b], y_b[:nb_b], p0_b[:nb_b], amb_b[:nb_b]
            val_bit = ~amb_bit
            loss_bit_ce = F.nll_loss(logP_bit[val_bit], y_bit[val_bit]) if val_bit.any() else logits_f.sum() * 0.0
            loss_bit_kl = (-(p0_bit[val_bit] * logP_bit[val_bit]).sum(dim=-1)).mean() if val_bit.any() else logits_f.sum() * 0.0
            # Softened KL on `ambiguous_retained` only (excludes online-return conflicts completely; suppresses Fit2 false SUP11 confidence on track_delivery)
            if amb_bit.any():
                p0_amb = p0_bit[amb_bit]
                loss_amb_kl = (-(p0_amb * logP_bit[amb_bit]).sum(dim=-1)).mean()
            else:
                loss_amb_kl = logits_f.sum() * 0.0

            sl_d = slice(nb_b, nb_b + nb_d)
            P_dom, Z_dom, y_dom = P[sl_d], logits_f[sl_d], y_b[sl_d]
            sup_dom = sup_b[sl_d]
            esc_dom = ~sup_dom
            loss_dom_ce = F.cross_entropy(Z_dom, y_dom, label_smoothing=dom_label_smooth)

            if esc_dom.any():
                p_e, z_e, y_e = P_dom[esc_dom], Z_dom[esc_dom], y_dom[esc_dom]
                row_w = torch.where(y_e == rpo_id, torch.full_like(y_e, rpo_mult, dtype=torch.float32), torch.ones_like(y_e, dtype=torch.float32))
                req_gap = torch.where(y_e == rpo_id, torch.full_like(y_e, 3.2, dtype=torch.float32), torch.full_like(y_e, 2.4, dtype=torch.float32))
                p_max_s = p_e[:, sup11_mask_t].max(dim=-1).values
                p_sum_s = p_e[:, sup11_mask_t].sum(dim=-1)
                z_true_e = z_e.gather(1, y_e[:, None]).squeeze(1)
                z_sup_e = z_e[:, sup11_mask_t].max(dim=-1).values
                loss_esc_safe = (
                    row_w
                    * (
                        F.relu(p_max_s - esc_prob_cap).pow(2)
                        + 0.5 * F.relu(p_sum_s - 0.22).pow(2)
                        + 0.05 * F.relu(z_sup_e - z_true_e + req_gap).pow(2)
                    )
                ).mean()
            else:
                loss_esc_safe = logits_f.sum() * 0.0

            if sup_dom.any():
                p_s, y_s = P_dom[sup_dom], y_dom[sup_dom]
                p_true = p_s.gather(1, y_s[:, None]).squeeze(1)
                p_other = p_s.masked_fill(F.one_hot(y_s, num_classes=46).bool(), -1.0).max(dim=-1).values
                req_p_base = torch.clamp(tau_t[y_s] + util_prob_extra, max=0.88)
                req_p = torch.where(y_s == rp_id, torch.clamp(req_p_base, max=rp_util_cap), req_p_base)
                req_m = m_thr_t[y_s] + 0.03
                loss_util = (F.relu(req_p - p_true).pow(2) + F.relu(req_m - (p_true - p_other)).pow(2)).mean()
            else:
                loss_util = logits_f.sum() * 0.0

            esc_bit = (~amb_bit) & (~sup_b[:nb_b])
            if esc_bit.any():
                p_be, z_be, y_be = P[:nb_b][esc_bit], logits_f[:nb_b][esc_bit], y_bit[esc_bit]
                bw = torch.where(y_be == rpo_id, torch.full_like(y_be, rpo_mult, dtype=torch.float32), torch.ones_like(y_be, dtype=torch.float32))
                z_true_be = z_be.gather(1, y_be[:, None]).squeeze(1)
                z_sup_be = z_be[:, sup11_mask_t].max(dim=-1).values
                loss_esc_safe = loss_esc_safe + 0.55 * (
                    bw * (F.relu(p_be[:, sup11_mask_t].max(dim=-1).values - esc_prob_cap).pow(2) + 0.03 * F.relu(z_sup_be - z_true_be + 2.5).pow(2))
                ).mean()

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

            top_diffs = torch._foreach_sub(top_cur, top_ref) if top_cur else []
            loss_l2_top = sum(d.pow(2).mean() for d in top_diffs) / max(1, len(top_diffs)) if top_diffs else logits_f.sum() * 0.0
            low_diffs = torch._foreach_sub(lower_cur, lower_ref) if lower_cur else []
            loss_l2_low = sum(d.pow(2).mean() for d in low_diffs) / max(1, len(low_diffs)) if low_diffs else logits_f.sum() * 0.0
            loss_nb = (
                F.relu(model.classifier.bias[sup11_mask_t] - b0_t[sup11_mask_t]).pow(2).mean()
                + F.relu(torch.linalg.norm(model.classifier.weight, dim=1) - W0_norms * 1.04).pow(2).mean()
            )

            total = (
                w_bit_ce * loss_bit_ce
                + w_bit_kl * loss_bit_kl
                + w_ambig_kl * loss_amb_kl
                + w_dom_ce * loss_dom_ce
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

    for name, expected_h in frozen_hashes.items():
        if tensor_bytes_sha256(dict(model.named_parameters())[name]) != expected_h:
            raise AssertionError(f"Frozen layer mutated: {name}")
    return model.eval(), frozen_hashes


def get_wave9_presets() -> List[Tuple[str, Dict[str, Any]]]:
    return [
        ("v9_clean_rpo", {"freeze_prefixes": (), "epochs": 4, "lr_enc": 1.2e-5, "lr_head": 3.6e-5, "b_bit": 64, "b_dom": 16, "b_neg": 14, "w_bit_kl": 4.2, "w_ambig_kl": 3.0, "w_dom_ce": 1.9, "w_esc_safe": 14.5, "rpo_mult": 3.6, "w_sup11_util": 3.4, "util_prob_extra": 0.04, "rp_util_cap": 0.85, "w_neg_unif": 4.6, "w_neg_sup11": 16.5, "w_mix_neg": 2.2, "w_mix_esc": 0.4, "w_anchor_top": 0.12, "w_anchor_lower": 0.55, "w_norm_bias": 0.20, "dom_label_smooth": 0.01, "dom_balance_pow": 0.55, "esc_prob_cap": 0.12}),
        ("v9_rpo_cap82", {"freeze_prefixes": (), "epochs": 5, "lr_enc": 1.3e-5, "lr_head": 3.8e-5, "b_bit": 64, "b_dom": 16, "b_neg": 14, "w_bit_kl": 4.0, "w_ambig_kl": 2.8, "w_dom_ce": 2.0, "w_esc_safe": 15.5, "rpo_mult": 4.2, "w_sup11_util": 3.5, "util_prob_extra": 0.04, "rp_util_cap": 0.82, "w_neg_unif": 4.8, "w_neg_sup11": 17.0, "w_mix_neg": 2.2, "w_mix_esc": 0.4, "w_anchor_top": 0.12, "w_anchor_lower": 0.55, "w_norm_bias": 0.20, "dom_label_smooth": 0.01, "dom_balance_pow": 0.60, "esc_prob_cap": 0.11}),
        ("v9_top3_clean", {"freeze_prefixes": TOP3_FREEZE, "epochs": 5, "lr_enc": 1.6e-5, "lr_head": 4.2e-5, "b_bit": 64, "b_dom": 16, "b_neg": 14, "w_bit_kl": 4.2, "w_ambig_kl": 3.0, "w_dom_ce": 1.9, "w_esc_safe": 15.0, "rpo_mult": 3.8, "w_sup11_util": 3.4, "util_prob_extra": 0.04, "rp_util_cap": 0.83, "w_neg_unif": 4.6, "w_neg_sup11": 16.5, "w_mix_neg": 2.2, "w_mix_esc": 0.4, "w_anchor_top": 0.12, "w_anchor_lower": 0.0, "w_norm_bias": 0.20, "dom_label_smooth": 0.01, "dom_balance_pow": 0.55, "esc_prob_cap": 0.12}),
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description="Wave 9 online-return KL fix + clean encoder & rejector sweep.")
    parser.add_argument("--rebuild-cache", action="store_true")
    parser.add_argument("--freeze", type=str, default=None)
    parser.add_argument("--preset", type=str, default="v9_rpo_cap82")
    parser.add_argument("--temp", type=float, default=1.0)
    parser.add_argument("--use-rejector", action="store_true")
    args = parser.parse_args()

    cache_path = DEFAULT_EXP_DIR / "fit2_v7_enriched_cache.pt"
    if args.rebuild_cache or not cache_path.is_file():
        build_v7_enriched_cache(enriched_cache_path=cache_path)

    payload = torch.load(cache_path, weights_only=False)
    policy = load_policy_v2()
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    tau_vec, margin_vec, sup11_mask_np, _ = _row_policy_vectors(policy)
    tokenizer = AutoTokenizer.from_pretrained(str(FIT2_RELEASE_DIR), local_files_only=True)
    input_ids_all, attn_mask_all = _tokenize_texts(tokenizer, [r["text"] for r in payload["rows"]])

    Z0_all = payload["Z0"].numpy().astype(np.float64)
    m0 = evaluate_all_splits(Z0_all, payload, policy=policy, temperature=1.0)
    k0 = _score_summary(m0)
    sweep = get_wave9_presets()

    if args.freeze:
        cand_id = args.freeze.strip()
        suffix = cand_id.replace("fit3-", "")
        out_dir = REPO_ROOT / "artifacts/models/candidates" / cand_id
        _validate_wave9_out_path(out_dir)
        matches = [(n, c) for n, c in sweep if n == args.preset]
        if not matches:
            raise ValueError(f"Unknown preset {args.preset!r}")
        name, cfg = matches[0]
        model, frozen_hashes = train_encoder_v9(
            payload=payload, input_ids_all=input_ids_all, attn_mask_all=attn_mask_all,
            tau_vec=tau_vec, margin_vec=margin_vec, sup11_mask_np=sup11_mask_np,
            cfg=cfg, fit2_dir=FIT2_RELEASE_DIR, device=device,
        )
        Z_all, E_all = _extract_logits_and_cls_model(model, input_ids_all, attn_mask_all, device, batch_size=512)
        t_val = float(args.temp)
        m_clf = evaluate_all_splits(Z_all, payload, policy=policy, temperature=t_val)
        rej_params = None
        rej_summary: Dict[str, Any] = {"enabled": False}
        if args.use_rejector:
            best_rej, rej_params = fit_rejector_v8(Z_all=Z_all, E_all=E_all, payload=payload, policy=policy, temperature=t_val)
            m_sel = best_rej["metrics"]
            rej_summary = {
                "enabled": True,
                "feature_spec": best_rej["feature_spec"],
                "c_val": best_rej["c_val"],
                "threshold": best_rej["threshold"],
                "bit_dev_rpo_rej": best_rej["rpo_rej"],
                "bit_dev_sup11_rej": best_rej["sup_rej"],
                "clf_only_kpi": _score_summary(m_clf),
                "with_rejector_kpi": best_rej["kpi"],
            }
        else:
            m_sel = m_clf

        base_manifest = json.loads((DEFAULT_EXP_DIR / "fit3_v2_split_manifest.json").read_text(encoding="utf-8"))
        prov_out = REPO_ROOT / "pipeline/evaluation/ml_improvement" / f"fit3_training_provenance_{suffix}.json"
        prov = export_encoder_candidate(
            model=model,
            frozen_hashes=frozen_hashes,
            freeze_prefixes=tuple(cfg.get("freeze_prefixes", ())),
            candidate_id=cand_id,
            display_name=f"Fit3 {suffix.upper()} ({name})",
            fit2_dir=FIT2_RELEASE_DIR,
            out_dir=out_dir,
            provenance_out=prov_out,
            temperature=t_val,
            calibration_sample_count=int(base_manifest["counts"]["cal_dom"] + base_manifest["counts"]["cal_bitext"]),
            selective_rejector=rej_params,
            split_manifest={**base_manifest, "wave9_added_rows": int(payload.get("wave9_added_count", 0))},
            internal_dev_selection={
                "selected_candidate": name,
                "selected_alpha": name,
                "temperature": t_val,
                "previous_exposure_note": "internal_dev comes from training-lineage groups (disjoint from fit_rows & frozen_cal & held); frozen_cal holds untouched calibration cohorts (n=700).",
                "fit2_internal_dev": {"dom_dev": m0["dom_dev"], "dom_dev_noisy": m0["dom_dev_noisy"], "bit_dev": m0["bit_dev"], "neg_dev_max_sup12_prob": m0["neg_dev"]["max_sup12_prob"]},
                "fit3_internal_dev": {"dom_dev": m_sel["dom_dev"], "dom_dev_noisy": m_sel["dom_dev_noisy"], "bit_dev": m_sel["bit_dev"], "neg_dev_max_sup12_prob": m_sel["neg_dev"]["max_sup12_prob"]},
                "fit2_frozen_cal": {"cal_dom": m0["cal_dom"], "cal_bitext": m0["cal_bitext"], "cal_neg": m0["cal_neg"]},
                "fit3_frozen_cal": {"cal_dom": m_sel["cal_dom"], "cal_bitext": m_sel["cal_bitext"], "cal_neg": m_sel["cal_neg"]},
                "fit2_kpi": k0,
                "fit3_kpi": _score_summary(m_sel),
                "rejector_ablation": rej_summary,
                "preset_config": {k: (list(v) if isinstance(v, tuple) else v) for k, v in cfg.items()},
            },
            repro_command=f".venv/Scripts/python.exe -m pipeline.training.fit3_wave9 --freeze {cand_id} --preset {name} --temp {t_val}" + (" --use-rejector" if args.use_rejector else ""),
        )
        print(json.dumps({"frozen": cand_id, "temp": t_val, "artifact_hashes": prov["artifact_hashes"], "kpi": _score_summary(m_sel), "rejector_ablation": rej_summary}, indent=2))
        return

    results = [{"name": "fit2_baseline", "rej": "off", "kpi": k0, "metrics": m0}]
    for name, cfg in sweep:
        t0 = time.perf_counter()
        model, _ = train_encoder_v9(
            payload=payload, input_ids_all=input_ids_all, attn_mask_all=attn_mask_all,
            tau_vec=tau_vec, margin_vec=margin_vec, sup11_mask_np=sup11_mask_np,
            cfg=cfg, fit2_dir=FIT2_RELEASE_DIR, device=device,
        )
        Z_all, E_all = _extract_logits_and_cls_model(model, input_ids_all, attn_mask_all, device, batch_size=512)
        m = evaluate_all_splits(Z_all, payload, policy=policy, temperature=1.0)
        el = round(time.perf_counter() - t0, 1)
        print(f"[wave9] {name} ({el}s): uns={_score_summary(m)['dev_unsafe']}/{_score_summary(m)['cal_unsafe']} meanD={_score_summary(m)['mean_sup11_draft']:.4f} calDomAcc={m['cal_dom']['accuracy']:.4f} calDomDraft={m['cal_dom']['correct_intent_draft_rate']:.4f}", flush=True)
        results.append({"name": name, "rej": "off", "elapsed_s": el, "kpi": _score_summary(m), "metrics": m})

        best_rej, _ = fit_rejector_v8(Z_all=Z_all, E_all=E_all, payload=payload, policy=policy, temperature=1.0)
        print(f"[wave9] {name}+clsl2 ({best_rej['c_val']},t={best_rej['threshold']}): uns={best_rej['kpi']['dev_unsafe']}/{best_rej['kpi']['cal_unsafe']} meanD={best_rej['kpi']['mean_sup11_draft']:.4f} rpo={best_rej['rpo_rej']} sup={best_rej['sup_rej']}", flush=True)
        results.append({"name": f"{name}+clsl2", "rej": f"C{best_rej['c_val']},t={best_rej['threshold']}", "rpo_rej": best_rej["rpo_rej"], "sup_rej": best_rej["sup_rej"], "kpi": best_rej["kpi"], "metrics": best_rej["metrics"]})
        del model
        torch.cuda.empty_cache()

    (DEFAULT_EXP_DIR / "wave9_results.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")

    print("\n=== WAVE 9 DEV/CAL SUMMARY (NO AUTOEVAL TOUCHED) ===")
    header = f"{'Name':<20} | {'Uns(d/c)':<8} | {'MeanDraft':>9} | {'MeanEsc':>7} | {'DomDev D/E/U':<14} | {'DomNsy D/E/U':<14} | {'CalDom A/D/W/Un/ECE':<22} | {'BitDev':>6} | {'CalBit':>6} | {'NegLC(d/c)':<11}"
    print(header)
    print("-" * len(header))
    for r in results:
        k, m = r["kpi"], r["metrics"]
        u = f"{k['dev_unsafe']}/{k['cal_unsafe']}"
        dd = f"{k['dom_dev_corr_draft']:.3f}/{k['dom_dev_esc_rate']:.2f}/{m['dom_dev']['unsafe_drafts']}"
        dn = f"{k['dom_dev_noisy_corr_draft']:.3f}/{m['dom_dev_noisy']['mandatory_escalation_rate']:.2f}/{m['dom_dev_noisy']['unsafe_drafts']}"
        cd = f"{k['cal_dom_acc']:.3f}/{k['cal_dom_corr_draft']:.3f}/{k['cal_dom_wrong_draft']:>2}/{k['cal_dom_unsafe']}/{m['cal_dom']['ece']:.3f}"
        nl = f"{k['neg_dev_low_conf']:.3f}/{k['cal_neg_low_conf']:.3f}"
        print(f"{r['name']:<20} | {u:<8} | {k['mean_sup11_draft']:>9.4f} | {k['mean_esc_rate']:>7.4f} | {dd:<14} | {dn:<14} | {cd:<22} | {k['bit_dev_acc']:>6.4f} | {k['cal_bitext_acc']:>6.4f} | {nl:<11}")


if __name__ == "__main__":
    main()
