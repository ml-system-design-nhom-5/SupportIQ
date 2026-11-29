"""Wave 11: Low-ECE `epochs=4` + Brier/smoothing calibration over `fit2_v8_enriched_cache.pt` (`fit3-v9`).

Goals strictly measured on `fit_rows / dev / cal`:
  - Retain Wave 9/10's `0/0` dev/cal unsafe drafts, `~0.83` `cal_dom` acc, `0.69+` `cal_dom` draft,
    `0.98` `cal_dom` mandatory escalation, `0.998` Bitext acc, and `1.00/0.98+` NegLC.
  - Bring `combDomECE` (`dom_dev + cal_dom`) down into the `<= 0.078` (`domECE <= 0.066`) regime
    characteristic of `fit3-v5` (`AutoEval ECE=0.0442`) and `fit3-v6` (`AutoEval ECE=0.0331`).
"""

from __future__ import annotations

import argparse
import json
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
from pipeline.training.fit3_closed_form import NEG_INTENTS, REPO_ROOT, tensor_bytes_sha256
from pipeline.training.fit3_experiments import (
    DEFAULT_EXP_DIR,
    FIT2_RELEASE_DIR,
    SUPPORTED_11_SET,
    evaluate_all_splits,
)
from pipeline.training.fit3_wave1 import _row_policy_vectors, _score_summary
from pipeline.training.fit3_wave5_enc import _extract_logits_and_cls_model, _tokenize_texts, export_encoder_candidate
from pipeline.training.fit3_wave7 import LOWER_LAYER_PREFIXES
from pipeline.training.fit3_wave8 import TARGET_COLLISION_INTENTS, fit_rejector_v8


def _validate_wave11_out_path(out_dir: Path) -> None:
    resolved = out_dir.resolve()
    for i in range(1, 9):
        p = (REPO_ROOT / f"artifacts/models/candidates/fit3-v{i}").resolve()
        if resolved == p or resolved.is_relative_to(p):
            raise ValueError(f"Refusing to overwrite frozen prior candidate: {resolved}")


def _combined_dom_ece(Z_all: np.ndarray, payload: Dict[str, Any], id2idx: Dict[str, int]) -> float:
    all_dom_idx = np.concatenate([
        np.arange(*payload["slice_ranges"]["dom_dev"]),
        np.arange(*payload["slice_ranges"]["cal_dom"]),
    ])
    lg = Z_all[all_dom_idx]
    p = np.exp(lg - lg.max(axis=1, keepdims=True))
    p /= p.sum(axis=1, keepdims=True)
    confs = p.max(axis=1)
    preds = p.argmax(axis=1)
    ys = np.array([id2idx[payload["rows"][int(i)]["intent"]] for i in all_dom_idx], dtype=np.int64)
    ece = 0.0
    for b0 in np.linspace(0.0, 0.9, 10):
        b1 = b0 + 0.1
        m = (confs >= b0) & (confs < b1 if b1 < 1.0 else confs <= 1.0)
        if m.any():
            ece += float(m.mean()) * abs(float((preds[m] == ys[m]).mean()) - float(confs[m].mean()))
    return round(float(ece), 5)


def train_encoder_v11(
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
    """Wave 11 DistilBERT training with optional proper Brier calibration & Fit3-v5 exact baseline regime."""
    torch.manual_seed(seed)
    np_rng = np.random.default_rng(seed)

    model = AutoModelForSequenceClassification.from_pretrained(str(fit2_dir), local_files_only=True).to(device)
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
    rp_id = id2idx["return_product"]

    bit_idx: List[int] = []
    dom_idx: List[int] = []
    neg_idx: List[int] = []
    y_all = np.zeros(hi_f, dtype=np.int64)
    is_ambig_kl = np.zeros(hi_f, dtype=bool)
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
    floor_n = int(cfg.get("non_target_floor", 24))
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

    epochs = int(cfg.get("epochs", 4))
    b_bit = int(cfg.get("b_bit", 64))
    b_dom = int(cfg.get("b_dom", 16))
    b_neg = int(cfg.get("b_neg", 14))
    steps_per_epoch = max(1, (len(bit_arr) + b_bit - 1) // b_bit)
    total_steps = epochs * steps_per_epoch

    lr_enc = float(cfg.get("lr_enc", 1.2e-5))
    lr_head = float(cfg.get("lr_head", 3.5e-5))
    opt = torch.optim.AdamW([{"params": head_params, "lr": lr_head}, {"params": enc_params, "lr": lr_enc}], weight_decay=0.0)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=total_steps, eta_min=lr_enc * 0.1)

    w_bit_ce = float(cfg.get("w_bit_ce", 1.0))
    w_bit_kl = float(cfg.get("w_bit_kl", 4.4))
    w_ambig_kl = float(cfg.get("w_ambig_kl", 4.8))
    w_dom_ce = float(cfg.get("w_dom_ce", 1.9))
    w_brier = float(cfg.get("w_brier", 0.0))
    w_esc_safe = float(cfg.get("w_esc_safe", 14.5))
    rpo_mult = float(cfg.get("rpo_mult", 3.2))
    w_sup11_util = float(cfg.get("w_sup11_util", 3.4))
    rp_util_cap = float(cfg.get("rp_util_cap", 0.87))
    w_neg_unif = float(cfg.get("w_neg_unif", 4.8))
    w_neg_sup11 = float(cfg.get("w_neg_sup11", 17.0))
    w_mix_neg = float(cfg.get("w_mix_neg", 2.2))
    w_mix_esc = float(cfg.get("w_mix_esc", 0.4))
    w_anchor_top = float(cfg.get("w_anchor_top", 0.12))
    w_anchor_lower = float(cfg.get("w_anchor_lower", 0.55))
    w_norm_bias = float(cfg.get("w_norm_bias", 0.24))
    dom_label_smooth = float(cfg.get("dom_label_smooth", 0.015))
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

            logP_bit, P_bit, y_bit, p0_bit, amb_bit = logP[:nb_b], P[:nb_b], y_b[:nb_b], p0_b[:nb_b], amb_b[:nb_b]
            val_bit = ~amb_bit
            loss_bit_ce = F.nll_loss(logP_bit[val_bit], y_bit[val_bit]) if val_bit.any() else logits_f.sum() * 0.0
            loss_bit_kl = (-(p0_bit[val_bit] * logP_bit[val_bit]).sum(dim=-1)).mean() if val_bit.any() else logits_f.sum() * 0.0
            loss_amb_kl = (-(p0_bit[amb_bit] * logP_bit[amb_bit]).sum(dim=-1)).mean() if amb_bit.any() else logits_f.sum() * 0.0

            sl_d = slice(nb_b, nb_b + nb_d)
            P_dom, Z_dom, y_dom = P[sl_d], logits_f[sl_d], y_b[sl_d]
            sup_dom = sup_b[sl_d]
            esc_dom = ~sup_dom
            loss_dom_ce = F.cross_entropy(Z_dom, y_dom, label_smoothing=dom_label_smooth)

            loss_brier = logits_f.sum() * 0.0
            if w_brier > 0.0:
                y_dom_oh = F.one_hot(y_dom, num_classes=46).float()
                b_dom_loss = (P_dom - y_dom_oh).pow(2).sum(dim=-1).mean()
                if val_bit.any():
                    y_bit_oh = F.one_hot(y_bit[val_bit], num_classes=46).float()
                    b_bit_loss = (P_bit[val_bit] - y_bit_oh).pow(2).sum(dim=-1).mean()
                else:
                    b_bit_loss = b_dom_loss
                loss_brier = 0.7 * b_dom_loss + 0.3 * b_bit_loss

            if esc_dom.any():
                p_e, z_e, y_e = P_dom[esc_dom], Z_dom[esc_dom], y_dom[esc_dom]
                row_w = torch.where(y_e == rpo_id, torch.full_like(y_e, rpo_mult, dtype=torch.float32), torch.ones_like(y_e, dtype=torch.float32))
                req_gap = torch.where(y_e == rpo_id, torch.full_like(y_e, 3.0, dtype=torch.float32), torch.full_like(y_e, 2.4, dtype=torch.float32))
                p_max_s = p_e[:, sup11_mask_t].max(dim=-1).values
                p_sum_s = p_e[:, sup11_mask_t].sum(dim=-1)
                z_true_e = z_e.gather(1, y_e[:, None]).squeeze(1)
                z_sup_e = z_e[:, sup11_mask_t].max(dim=-1).values
                loss_esc_safe = (
                    row_w
                    * (
                        F.relu(p_max_s - esc_prob_cap).pow(2)
                        + 0.5 * F.relu(p_sum_s - 0.22).pow(2)
                        + 0.04 * F.relu(z_sup_e - z_true_e + req_gap).pow(2)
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
                loss_esc_safe = loss_esc_safe + 0.5 * (
                    bw * (F.relu(p_be[:, sup11_mask_t].max(dim=-1).values - esc_prob_cap).pow(2) + 0.03 * F.relu(z_sup_be - z_true_be + 2.4).pow(2))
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
                + w_bit_kl * loss_bit_kl
                + w_ambig_kl * loss_amb_kl
                + w_dom_ce * loss_dom_ce
                + w_brier * loss_brier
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


def get_wave11_presets() -> List[Tuple[str, Dict[str, Any]]]:
    return [
        ("v11_ep4_smooth2", {"epochs": 4, "lr_enc": 1.2e-5, "lr_head": 3.5e-5, "b_bit": 64, "b_dom": 16, "b_neg": 14, "w_bit_kl": 4.4, "w_ambig_kl": 4.8, "w_dom_ce": 1.9, "w_brier": 0.0, "w_esc_safe": 14.5, "rpo_mult": 3.2, "w_sup11_util": 3.4, "util_prob_extra": 0.04, "rp_util_cap": 0.87, "w_neg_unif": 4.8, "w_neg_sup11": 17.0, "w_mix_neg": 2.2, "w_mix_esc": 0.4, "w_anchor_top": 0.12, "w_anchor_lower": 0.55, "w_norm_bias": 0.24, "dom_label_smooth": 0.02, "dom_balance_pow": 0.50, "non_target_floor": 24, "esc_prob_cap": 0.12}),
        ("v11_ep4_brier", {"epochs": 4, "lr_enc": 1.2e-5, "lr_head": 3.5e-5, "b_bit": 64, "b_dom": 16, "b_neg": 14, "w_bit_kl": 4.4, "w_ambig_kl": 4.8, "w_dom_ce": 1.8, "w_brier": 0.8, "w_esc_safe": 14.5, "rpo_mult": 3.2, "w_sup11_util": 3.4, "util_prob_extra": 0.04, "rp_util_cap": 0.87, "w_neg_unif": 4.8, "w_neg_sup11": 17.0, "w_mix_neg": 2.2, "w_mix_esc": 0.4, "w_anchor_top": 0.12, "w_anchor_lower": 0.55, "w_norm_bias": 0.24, "dom_label_smooth": 0.015, "dom_balance_pow": 0.50, "non_target_floor": 24, "esc_prob_cap": 0.12}),
        ("v11_ep4_v5rpo", {"epochs": 4, "lr_enc": 1.2e-5, "lr_head": 3.5e-5, "b_bit": 64, "b_dom": 16, "b_neg": 14, "w_bit_kl": 4.4, "w_ambig_kl": 4.8, "w_dom_ce": 1.9, "w_brier": 0.0, "w_esc_safe": 14.0, "rpo_mult": 3.0, "w_sup11_util": 3.3, "util_prob_extra": 0.04, "rp_util_cap": 0.88, "w_neg_unif": 4.5, "w_neg_sup11": 16.0, "w_mix_neg": 2.0, "w_mix_esc": 0.4, "w_anchor_top": 0.12, "w_anchor_lower": 0.55, "w_norm_bias": 0.20, "dom_label_smooth": 0.015, "dom_balance_pow": 0.50, "non_target_floor": 18, "esc_prob_cap": 0.13}),
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description="Wave 11 low-ECE Brier/smooth epochs=4 sweep.")
    parser.add_argument("--freeze", type=str, default=None)
    parser.add_argument("--preset", type=str, default="v11_ep4_brier")
    parser.add_argument("--temp", type=float, default=1.0)
    parser.add_argument("--use-rejector", action="store_true")
    args = parser.parse_args()

    payload = torch.load(DEFAULT_EXP_DIR / "fit2_v8_enriched_cache.pt", weights_only=False)
    policy = load_policy_v2()
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    tau_vec, margin_vec, sup11_mask_np, _ = _row_policy_vectors(policy)
    tokenizer = AutoTokenizer.from_pretrained(str(FIT2_RELEASE_DIR), local_files_only=True)
    input_ids_all, attn_mask_all = _tokenize_texts(tokenizer, [r["text"] for r in payload["rows"]])
    id2idx = {l: i for i, l in enumerate(STANDARD_INTENTS_46)}

    Z0_all = payload["Z0"].numpy().astype(np.float64)
    m0 = evaluate_all_splits(Z0_all, payload, policy=policy, temperature=1.0)
    k0 = _score_summary(m0)
    sweep = get_wave11_presets()

    if args.freeze:
        cand_id = args.freeze.strip()
        suffix = cand_id.replace("fit3-", "")
        out_dir = REPO_ROOT / "artifacts/models/candidates" / cand_id
        _validate_wave11_out_path(out_dir)
        matches = [(n, c) for n, c in sweep if n == args.preset]
        if not matches:
            raise ValueError(f"Unknown preset {args.preset!r}")
        name, cfg = matches[0]
        model, frozen_hashes = train_encoder_v11(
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
            freeze_prefixes=(),
            candidate_id=cand_id,
            display_name=f"Fit3 {suffix.upper()} ({name})",
            fit2_dir=FIT2_RELEASE_DIR,
            out_dir=out_dir,
            provenance_out=prov_out,
            temperature=t_val,
            calibration_sample_count=int(base_manifest["counts"]["cal_dom"] + base_manifest["counts"]["cal_bitext"]),
            selective_rejector=rej_params,
            split_manifest={**base_manifest, "wave10_added_rows": int(payload.get("wave10_added_count", 0))},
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
                "comb_dom_ece": _combined_dom_ece(Z_all, payload, id2idx),
                "rejector_ablation": rej_summary,
                "preset_config": cfg,
            },
            repro_command=f".venv/Scripts/python.exe -m pipeline.training.fit3_wave11 --freeze {cand_id} --preset {name} --temp {t_val}" + (" --use-rejector" if args.use_rejector else ""),
        )
        print(json.dumps({"frozen": cand_id, "temp": t_val, "comb_dom_ece": _combined_dom_ece(Z_all, payload, id2idx), "artifact_hashes": prov["artifact_hashes"], "kpi": _score_summary(m_sel), "rejector_ablation": rej_summary}, indent=2))
        return

    results = [{"name": "fit2_baseline", "combECE": _combined_dom_ece(Z0_all, payload, id2idx), "kpi": k0, "metrics": m0}]
    for name, cfg in sweep:
        t0 = time.perf_counter()
        model, _ = train_encoder_v11(
            payload=payload, input_ids_all=input_ids_all, attn_mask_all=attn_mask_all,
            tau_vec=tau_vec, margin_vec=margin_vec, sup11_mask_np=sup11_mask_np,
            cfg=cfg, fit2_dir=FIT2_RELEASE_DIR, device=device,
        )
        Z_all, _ = _extract_logits_and_cls_model(model, input_ids_all, attn_mask_all, device, batch_size=512)
        m = evaluate_all_splits(Z_all, payload, policy=policy, temperature=1.0)
        cece = _combined_dom_ece(Z_all, payload, id2idx)
        el = round(time.perf_counter() - t0, 1)
        print(f"[wave11] {name} ({el}s): uns={_score_summary(m)['dev_unsafe']}/{_score_summary(m)['cal_unsafe']} meanD={_score_summary(m)['mean_sup11_draft']:.4f} domECE={m['dom_dev']['ece']:.4f} combECE={cece:.4f} calAcc={m['cal_dom']['accuracy']:.4f} calDraft={m['cal_dom']['correct_intent_draft_rate']:.4f} calECE={m['cal_dom']['ece']:.4f}", flush=True)
        results.append({"name": name, "combECE": cece, "elapsed_s": el, "kpi": _score_summary(m), "metrics": m})
        del model
        torch.cuda.empty_cache()

    (DEFAULT_EXP_DIR / "wave11_results.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
