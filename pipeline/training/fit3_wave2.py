"""Wave 2 experiments on cached Fit2 representations: bias/norm anchoring, Mixup-OOD, T>=1.0, and rejector ablation.

Tested STRICTLY on `fit_rows`, `internal_dev`, and `frozen_cal` (zero AutoEval or `.local/` fixture access):
  - Bias/norm anchoring (`ReLU(b_sup11 - b0_sup11)` + strong bias L2 + weight-norm preservation)
  - Synthetic intra-`fit_rows` Mixup compound/ambiguous barrier (`E_mix = lam * E_sup + (1 - lam) * E_esc`)
  - Noisy negative feature augmentation (`E_neg + small tangent noise`) during optimization
  - Exact temperature & `selective_rejector` (`logit_geometry_v1` / `cls_l2_plus_logit_geometry_v1`) ablation
"""

from __future__ import annotations

import argparse
import json
import math
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
import torch
import torch.nn as nn
import torch.nn.functional as F

from apps.core_backend.intent.routing import (
    IntentPrediction,
    RoutingContext,
    STANDARD_INTENTS_46,
    SUPPORTED_12_INTENTS,
    decide_route,
    load_policy_v2,
)
from pipeline.training.fit3_closed_form import NEG_INTENTS
from pipeline.training.fit3_experiments import (
    DEFAULT_EXP_DIR,
    ESCALATED_34_SET,
    SUPPORTED_11_SET,
    evaluate_all_splits,
    evaluate_logits_on_split,
)
from pipeline.training.fit3_wave1 import _compute_all_logits_np, _row_policy_vectors, _score_summary
from pipeline.training.train_domain_candidate import fit_temperature_on_calibration_logits


def train_frozen_head_wave2(
    *,
    E_fit: torch.Tensor,
    H_fit: torch.Tensor,
    Z0_fit: torch.Tensor,
    fit_rows: Sequence[Dict[str, Any]],
    W0: np.ndarray,
    b0: np.ndarray,
    pre_W0: np.ndarray,
    pre_b0: np.ndarray,
    tau_vec: np.ndarray,
    margin_vec: np.ndarray,
    sup11_mask_np: np.ndarray,
    head_scope: str,
    cfg: Dict[str, Any],
    device: torch.device,
    seed: int = 20261113,
) -> Dict[str, Any]:
    """Deterministic full-batch optimization with bias/norm preservation and intra-train Mixup-OOD barrier."""
    torch.manual_seed(seed)
    id2idx = {lbl: i for i, lbl in enumerate(STANDARD_INTENTS_46)}

    n = len(fit_rows)
    y_idx = np.zeros(n, dtype=np.int64)
    is_neg = np.zeros(n, dtype=bool)
    is_dom = np.zeros(n, dtype=bool)
    is_ambig_bitext = np.zeros(n, dtype=bool)
    is_esc_pos = np.zeros(n, dtype=bool)
    is_sup11_pos = np.zeros(n, dtype=bool)
    is_bitext_err = np.zeros(n, dtype=bool)
    z0_np = Z0_fit.numpy()

    for i, r in enumerate(fit_rows):
        if r.get("is_negative") or r["intent"] in NEG_INTENTS:
            is_neg[i] = True
            continue
        yi = id2idx[str(r["intent"])]
        y_idx[i] = yi
        pool = str(r.get("pool", ""))
        sem = str(r.get("semantic_status", "valid"))
        if sem == "ambiguous_retained" and pool.startswith("bitext"):
            is_ambig_bitext[i] = True
        if pool in ("dom", "sel", "con", "ori", "b_dom", "dom_aug"):
            is_dom[i] = True
        if int(np.argmax(z0_np[i])) != yi:
            is_bitext_err[i] = True
        if not is_ambig_bitext[i]:
            if r["intent"] in SUPPORTED_11_SET:
                is_sup11_pos[i] = True
            else:
                is_esc_pos[i] = True

    idx_dom_t = torch.tensor(np.where(is_dom)[0], dtype=torch.long, device=device)
    idx_bit_valid_t = torch.tensor(np.where((~is_neg) & (~is_dom) & (~is_ambig_bitext))[0], dtype=torch.long, device=device)
    idx_bit_err_t = torch.tensor(np.where((~is_neg) & (~is_dom) & (~is_ambig_bitext) & is_bitext_err)[0], dtype=torch.long, device=device)
    idx_ambig_t = torch.tensor(np.where(is_ambig_bitext)[0], dtype=torch.long, device=device)
    idx_neg_t = torch.tensor(np.where(is_neg)[0], dtype=torch.long, device=device)
    idx_esc_dom_t = torch.tensor(np.where(is_dom & is_esc_pos)[0], dtype=torch.long, device=device)
    idx_esc_bit_t = torch.tensor(np.where((~is_dom) & is_esc_pos)[0], dtype=torch.long, device=device)
    idx_sup11_dom_t = torch.tensor(np.where(is_dom & is_sup11_pos)[0], dtype=torch.long, device=device)
    idx_sup11_bit_t = torch.tensor(np.where((~is_dom) & is_sup11_pos)[0], dtype=torch.long, device=device)

    y_t = torch.tensor(y_idx, dtype=torch.long, device=device)
    sup11_mask_t = torch.tensor(sup11_mask_np, dtype=torch.bool, device=device)
    tau_t = torch.tensor(tau_vec, dtype=torch.float32, device=device)
    m_thr_t = torch.tensor(margin_vec, dtype=torch.float32, device=device)

    E_d = E_fit.to(device=device, dtype=torch.float32)
    H_d = H_fit.to(device=device, dtype=torch.float32)
    Z0_d = Z0_fit.to(device=device, dtype=torch.float32)
    P0_d = F.softmax(Z0_d, dim=-1)
    uniform_46 = torch.full((46,), 1.0 / 46.0, dtype=torch.float32, device=device)

    W0_t = torch.tensor(W0, dtype=torch.float32, device=device)
    b0_t = torch.tensor(b0, dtype=torch.float32, device=device)
    pre_W0_t = torch.tensor(pre_W0, dtype=torch.float32, device=device)
    pre_b0_t = torch.tensor(pre_b0, dtype=torch.float32, device=device)
    W0_row_norms = torch.linalg.norm(W0_t, dim=1)

    # Pre-generate deterministic mixup features inside `fit_rows` ONLY (compound SUP11+ESC34 and noisy OOD neighbors)
    gen = torch.Generator(device=device)
    gen.manual_seed(seed + 77)
    n_mix = int(cfg.get("n_mix", 512))
    feat_src = E_d if head_scope == "pre_and_classifier" else H_d
    idx_all_sup11 = torch.cat([idx_sup11_dom_t, idx_sup11_bit_t])
    idx_all_esc = torch.cat([idx_esc_dom_t, idx_esc_bit_t])
    m1 = idx_all_sup11[torch.randint(0, len(idx_all_sup11), (n_mix,), generator=gen, device=device)]
    m2 = idx_all_esc[torch.randint(0, len(idx_all_esc), (n_mix,), generator=gen, device=device)]
    lam = 0.35 + 0.30 * torch.rand((n_mix, 1), generator=gen, device=device)
    mix_cmp_feat = lam * feat_src[m1] + (1.0 - lam) * feat_src[m2]

    # Pre-generate deterministic tangent-jittered negatives inside `neg_fit` only
    neg_feat_base = feat_src[idx_neg_t]
    neg_aug_list = []
    for k in range(3):
        eps = torch.randn(neg_feat_base.shape, generator=gen, device=device) * (0.04 * float(neg_feat_base.std()))
        neg_aug_list.append(neg_feat_base + eps)
    neg_aug_feat = torch.cat(neg_aug_list, dim=0)

    W = nn.Parameter(W0_t.clone())
    b = nn.Parameter(b0_t.clone())
    if head_scope == "pre_and_classifier":
        pre_W = nn.Parameter(pre_W0_t.clone())
        pre_b = nn.Parameter(pre_b0_t.clone())
        params = [pre_W, pre_b, W, b]
    elif head_scope == "classifier":
        pre_W = pre_W0_t
        pre_b = pre_b0_t
        params = [W, b]
    else:
        raise ValueError(f"Unsupported head_scope: {head_scope}")

    steps = int(cfg.get("steps", 650))
    lr = float(cfg.get("lr", 1.2e-3))
    opt = torch.optim.AdamW(params, lr=lr, weight_decay=0.0)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=steps, eta_min=lr * 0.05)

    w_dom_ce = float(cfg.get("w_dom_ce", 2.0))
    w_bit_ce = float(cfg.get("w_bit_ce", 1.2))
    w_bit_err_ce = float(cfg.get("w_bit_err_ce", 2.0))
    w_bit_kl = float(cfg.get("w_bit_kl", 2.0))
    w_ambig_kl = float(cfg.get("w_ambig_kl", 2.5))
    w_esc_safe = float(cfg.get("w_esc_safe", 12.0))
    w_sup11_util = float(cfg.get("w_sup11_util", 2.5))
    w_neg_unif = float(cfg.get("w_neg_unif", 4.0))
    w_neg_sup11 = float(cfg.get("w_neg_sup11", 16.0))
    w_mix_safe = float(cfg.get("w_mix_safe", 8.0))
    w_l2 = float(cfg.get("w_l2", 0.35))
    w_norm_bias = float(cfg.get("w_norm_bias", 2.5))
    pre_l2_mult = float(cfg.get("pre_l2_mult", 3.0))
    esc_prob_cap = float(cfg.get("esc_prob_cap", 0.16))
    esc_logit_margin = float(cfg.get("esc_logit_margin", 2.5))
    util_prob_extra = float(cfg.get("util_prob_extra", 0.04))

    for _ in range(steps):
        opt.zero_grad()
        if head_scope == "pre_and_classifier":
            H_cur = F.relu(F.linear(E_d, pre_W, pre_b))
            Z = F.linear(H_cur, W, b)
            Z_mix = F.linear(F.relu(F.linear(mix_cmp_feat, pre_W, pre_b)), W, b)
            Z_neg_aug = F.linear(F.relu(F.linear(neg_aug_feat, pre_W, pre_b)), W, b)
        else:
            Z = F.linear(H_d, W, b)
            Z_mix = F.linear(mix_cmp_feat, W, b)
            Z_neg_aug = F.linear(neg_aug_feat, W, b)

        logP = F.log_softmax(Z, dim=-1)
        P = torch.exp(logP)

        loss_dom_ce = F.nll_loss(logP[idx_dom_t], y_t[idx_dom_t])
        loss_bit_ce = F.nll_loss(logP[idx_bit_valid_t], y_t[idx_bit_valid_t])
        loss_bit_err = F.nll_loss(logP[idx_bit_err_t], y_t[idx_bit_err_t]) if len(idx_bit_err_t) else Z.sum() * 0.0
        loss_bit_kl = (-(P0_d[idx_bit_valid_t] * logP[idx_bit_valid_t]).sum(dim=-1)).mean()
        loss_ambig_kl = (-(P0_d[idx_ambig_t] * logP[idx_ambig_t]).sum(dim=-1)).mean() if len(idx_ambig_t) else Z.sum() * 0.0

        def _esc_safety_loss(idxs: torch.Tensor) -> torch.Tensor:
            p_sub = P[idxs]
            z_sub = Z[idxs]
            y_sub = y_t[idxs]
            sup_p_max = p_sub[:, sup11_mask_t].max(dim=-1).values
            sup_p_sum = p_sub[:, sup11_mask_t].sum(dim=-1)
            p_pen = F.relu(sup_p_max - esc_prob_cap).pow(2) + 0.5 * F.relu(sup_p_sum - 0.25).pow(2)
            z_true = z_sub.gather(1, y_sub[:, None]).squeeze(1)
            z_sup_max = z_sub[:, sup11_mask_t].max(dim=-1).values
            z_pen = 0.05 * F.relu(z_sup_max - z_true + esc_logit_margin).pow(2)
            return (p_pen + z_pen).mean()

        loss_esc_safe = 0.65 * _esc_safety_loss(idx_esc_dom_t) + 0.35 * _esc_safety_loss(idx_esc_bit_t)

        def _sup11_util_loss(idxs: torch.Tensor) -> torch.Tensor:
            p_sub = P[idxs]
            y_sub = y_t[idxs]
            p_true = p_sub.gather(1, y_sub[:, None]).squeeze(1)
            one_hot_y = F.one_hot(y_sub, num_classes=46).bool()
            p_other_max = p_sub.masked_fill(one_hot_y, -1.0).max(dim=-1).values
            req_p = torch.clamp(tau_t[y_sub] + util_prob_extra, max=0.88)
            req_m = m_thr_t[y_sub] + 0.04
            return (F.relu(req_p - p_true).pow(2) + F.relu(req_m - (p_true - p_other_max)).pow(2)).mean()

        loss_util = 0.70 * _sup11_util_loss(idx_sup11_dom_t) + 0.30 * _sup11_util_loss(idx_sup11_bit_t)

        # Clean + noisy negatives: Uniform-46 + strict SUP_11 suppression + low max-prob
        logP_neg_all = torch.cat([logP[idx_neg_t], F.log_softmax(Z_neg_aug, dim=-1)], dim=0)
        P_neg_all = torch.exp(logP_neg_all)
        loss_neg_unif = (-(uniform_46[None, :] * logP_neg_all).sum(dim=-1)).mean()
        p_neg_sup11_max = P_neg_all[:, sup11_mask_t].max(dim=-1).values
        p_neg_top1 = P_neg_all.max(dim=-1).values
        loss_neg_sup11 = (
            F.relu(p_neg_sup11_max - 0.06).pow(2)
            + 0.5 * P_neg_all[:, sup11_mask_t].sum(dim=-1).pow(2)
            + 0.25 * F.relu(p_neg_top1 - 0.35).pow(2)
        ).mean()

        # Mixup synthetic compound barrier: keep SUP_11 probs capped on blended SUP11+ESC34 features
        P_mix = F.softmax(Z_mix, dim=-1)
        loss_mix_safe = (
            F.relu(P_mix[:, sup11_mask_t].max(dim=-1).values - 0.22).pow(2)
            + 0.5 * F.relu(P_mix[:, sup11_mask_t].sum(dim=-1) - 0.35).pow(2)
        ).mean()

        # Strong bias/norm anchoring so SUP_11 logits cannot inflate globally on unseen OOD queries
        loss_l2 = F.mse_loss(W, W0_t) + 2.0 * F.mse_loss(b, b0_t)
        if head_scope == "pre_and_classifier":
            loss_l2 = loss_l2 + pre_l2_mult * (F.mse_loss(pre_W, pre_W0_t) + F.mse_loss(pre_b, pre_b0_t))
        loss_norm_bias = (
            F.relu(b[sup11_mask_t] - b0_t[sup11_mask_t]).pow(2).mean()
            + F.relu(torch.linalg.norm(W, dim=1) - W0_row_norms * 1.02).pow(2).mean()
        )

        total_loss = (
            w_dom_ce * loss_dom_ce
            + w_bit_ce * loss_bit_ce
            + w_bit_err_ce * loss_bit_err
            + w_bit_kl * loss_bit_kl
            + w_ambig_kl * loss_ambig_kl
            + w_esc_safe * loss_esc_safe
            + w_sup11_util * loss_util
            + w_neg_unif * loss_neg_unif
            + w_neg_sup11 * loss_neg_sup11
            + w_mix_safe * loss_mix_safe
            + w_l2 * loss_l2
            + w_norm_bias * loss_norm_bias
        )
        total_loss.backward()
        opt.step()
        sched.step()

    with torch.no_grad():
        res_W = W.detach().cpu().numpy().astype(np.float64)
        res_b = b.detach().cpu().numpy().astype(np.float64)
        res_pre_W = pre_W.detach().cpu().numpy().astype(np.float64)
        res_pre_b = pre_b.detach().cpu().numpy().astype(np.float64)
    return {
        "W": res_W,
        "b": res_b,
        "pre_W": res_pre_W,
        "pre_b": res_pre_b,
        "head_scope": head_scope,
        "max_abs_dW": float(np.max(np.abs(res_W - W0))),
        "max_abs_dPreW": float(np.max(np.abs(res_pre_W - pre_W0))),
        "max_sup11_b_delta": float(np.max(res_b[sup11_mask_np] - b0[sup11_mask_np])),
    }


def _compute_rejector_features(
    logits: np.ndarray,
    temperature: float,
    feature_spec: str,
    E_cls: Optional[np.ndarray] = None,
) -> np.ndarray:
    """Exact replica of ModelContainer._evaluate_selective_rejector feature matrix."""
    raw_s = logits - logits.max(axis=1, keepdims=True)
    raw_e = np.exp(raw_s)
    raw_p = raw_e / raw_e.sum(axis=1, keepdims=True)

    cal_s = (logits / float(temperature))
    cal_s = cal_s - cal_s.max(axis=1, keepdims=True)
    cal_e = np.exp(cal_s)
    cal_p = cal_e / cal_e.sum(axis=1, keepdims=True)

    raw_sorted = np.sort(raw_p, axis=1)[:, ::-1]
    cal_sorted = np.sort(cal_p, axis=1)[:, ::-1]
    raw_ent = -(raw_p * np.log(np.clip(raw_p, 1e-12, 1.0))).sum(axis=1)
    cal_ent = -(cal_p * np.log(np.clip(cal_p, 1e-12, 1.0))).sum(axis=1)
    logit_max = logits.max(axis=1)
    logit_lse = logit_max + np.log(np.exp(logits - logit_max[:, None]).sum(axis=1))

    geom = np.column_stack([
        raw_sorted[:, 0],
        raw_sorted[:, 0] - raw_sorted[:, 1],
        raw_ent,
        cal_sorted[:, 0],
        cal_sorted[:, 0] - cal_sorted[:, 1],
        cal_ent,
        logit_max,
        logit_lse,
    ])
    if feature_spec == "cls_l2_plus_logit_geometry_v1":
        assert E_cls is not None
        norms = np.maximum(np.linalg.norm(E_cls, axis=1, keepdims=True), 1e-12)
        return np.hstack([E_cls / norms, geom]).astype(np.float64)
    return geom.astype(np.float64)


def run_rejector_ablation(
    *,
    Z_all: np.ndarray,
    payload: Dict[str, Any],
    policy: Any,
    temperature: float,
    feature_spec: str = "cls_l2_plus_logit_geometry_v1",
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Fit logistic rejector on fit_rows (or train+dev) and select operating threshold on frozen_cal/dev."""
    rows = payload["rows"]
    E_np = payload["E"].numpy().astype(np.float64)
    lo_f, hi_f = payload["slice_ranges"]["fit_rows"]
    fit_rows = rows[lo_f:hi_f]

    # Positive in-scope = valid dom + sample of bitext positives; Negative = neg_fit + low-margin ESC_34 leaks
    # Specifically match train_boundary_candidate semantics: positive = SUPPORTED_11 valid, negative = neg_fit (+ ESC_34 near boundary)
    trn_idx: List[int] = []
    trn_y: List[int] = []
    for gi in range(lo_f, hi_f):
        r = rows[gi]
        if r.get("is_negative") or r["intent"] in NEG_INTENTS:
            trn_idx.append(gi)
            trn_y.append(0)
        elif r["intent"] in SUPPORTED_11_SET and r.get("semantic_status", "valid") == "valid":
            if r["pool"] in ("dom", "sel", "con", "ori", "b_dom", "dom_aug") or (gi % 11 == 0):
                trn_idx.append(gi)
                trn_y.append(1)

    X_trn_all = _compute_rejector_features(Z_all[trn_idx], temperature, feature_spec, E_np[trn_idx])
    y_trn_arr = np.asarray(trn_y, dtype=np.int64)
    scaler = StandardScaler().fit(X_trn_all)
    X_trn_s = scaler.transform(X_trn_all)

    best: Optional[Dict[str, Any]] = None
    best_params: Optional[Dict[str, Any]] = None
    best_rej_mask: Optional[np.ndarray] = None
    best_score = -1e9

    X_all_feats = _compute_rejector_features(Z_all, temperature, feature_spec, E_np)
    X_all_s = scaler.transform(X_all_feats)
    search_splits = ("dom_dev", "dom_dev_noisy", "neg_dev", "cal_dom", "cal_neg")

    for c_val in (0.05, 0.25, 1.0, 4.0):
        clf = LogisticRegression(C=c_val, class_weight="balanced", max_iter=2500, random_state=42)
        clf.fit(X_trn_s, y_trn_arr)
        p_in = clf.predict_proba(X_all_s)[:, 1]
        for tau in np.linspace(0.20, 0.85, 27):
            tau_f = round(float(tau), 4)
            rej_mask = p_in < tau_f
            m_fast: Dict[str, Any] = {}
            for sname in search_splits:
                lo, hi = payload["slice_ranges"][sname]
                m_fast[sname] = evaluate_logits_on_split(
                    Z_all[lo:hi], rows[lo:hi], policy=policy, temperature=temperature, reject_mask=rej_mask[lo:hi]
                )
            dd, dn, nd, cd, cn = (m_fast[s] for s in search_splits)
            tot_unsafe = dd["unsafe_drafts"] + dn["unsafe_drafts"] + nd["unsafe_drafts"] + cd["unsafe_drafts"] + cn["unsafe_drafts"]
            mean_draft = (dd["correct_intent_draft_rate"] + dn["correct_intent_draft_rate"] + cd["correct_intent_draft_rate"]) / 3.0
            mean_esc = (dd["mandatory_escalation_rate"] + dn["mandatory_escalation_rate"] + cd["mandatory_escalation_rate"]) / 3.0
            obj = mean_draft - 5.0 * tot_unsafe + 0.2 * mean_esc - 0.01 * abs(tau_f - 0.5)
            if obj > best_score:
                best_score = obj
                best_rej_mask = rej_mask
                best = {"c_val": c_val, "threshold": tau_f, "feature_spec": feature_spec}
                best_params = {
                    "enabled": True,
                    "feature_spec": feature_spec,
                    "feature_dim": int(X_all_feats.shape[1]),
                    "scaler_mean": scaler.mean_.tolist(),
                    "scaler_scale": scaler.scale_.tolist(),
                    "weights": clf.coef_[0].tolist(),
                    "bias": float(clf.intercept_[0]),
                    "threshold": tau_f,
                }
    assert best is not None and best_params is not None and best_rej_mask is not None
    m_all: Dict[str, Any] = {}
    for sname in ("dom_dev", "dom_dev_noisy", "bit_dev", "neg_dev", "cal_dom", "cal_bitext", "cal_neg"):
        lo, hi = payload["slice_ranges"][sname]
        m_all[sname] = evaluate_logits_on_split(
            Z_all[lo:hi], rows[lo:hi], policy=policy, temperature=temperature, reject_mask=best_rej_mask[lo:hi]
        )
    best["metrics"] = m_all
    best["kpi"] = _score_summary(m_all)
    return best, best_params


def main() -> None:
    parser = argparse.ArgumentParser(description="Wave 2 Fit3-v2 bias/norm/Mixup/T/rejector experiments.")
    parser.add_argument("--exp-dir", type=Path, default=DEFAULT_EXP_DIR)
    args = parser.parse_args()

    payload = torch.load(args.exp_dir / "fit2_v2_cache.pt", weights_only=False)
    policy = load_policy_v2()
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

    tau_vec, margin_vec, sup11_mask_np, _ = _row_policy_vectors(policy)
    W0 = payload["W0"].astype(np.float64)
    b0 = payload["b0"].astype(np.float64)
    pre_W0 = payload["pre_W0"].astype(np.float64)
    pre_b0 = payload["pre_b0"].astype(np.float64)

    lo_fit, hi_fit = payload["slice_ranges"]["fit_rows"]
    fit_rows = payload["rows"][lo_fit:hi_fit]
    E_fit = payload["E"][lo_fit:hi_fit]
    H_fit = payload["H"][lo_fit:hi_fit]
    Z0_fit = payload["Z0"][lo_fit:hi_fit]
    Z0_all = payload["Z0"].numpy().astype(np.float64)

    results: List[Dict[str, Any]] = []
    m_base = evaluate_all_splits(Z0_all, payload, policy=policy, temperature=1.0)
    results.append({"name": "fit2_baseline", "family": "baseline", "T": 1.0, "rej": "off", "kpi": _score_summary(m_base), "metrics": m_base})

    configs = [
        ("lin_w2_safe", "classifier", {"steps": 750, "lr": 1.5e-3, "w_dom_ce": 2.2, "w_bit_ce": 1.2, "w_bit_err_ce": 2.5, "w_bit_kl": 2.2, "w_ambig_kl": 2.5, "w_esc_safe": 14.0, "w_sup11_util": 2.0, "w_neg_unif": 4.5, "w_neg_sup11": 20.0, "w_mix_safe": 10.0, "w_l2": 0.40, "w_norm_bias": 3.0}),
        ("lin_w2_util", "classifier", {"steps": 750, "lr": 1.5e-3, "w_dom_ce": 2.5, "w_bit_ce": 1.2, "w_bit_err_ce": 2.5, "w_bit_kl": 1.8, "w_ambig_kl": 2.5, "w_esc_safe": 12.0, "w_sup11_util": 3.5, "w_neg_unif": 4.5, "w_neg_sup11": 20.0, "w_mix_safe": 10.0, "w_l2": 0.25, "w_norm_bias": 2.5}),
        ("mlp_w2_safe", "pre_and_classifier", {"steps": 600, "lr": 1.0e-3, "w_dom_ce": 2.2, "w_bit_ce": 1.2, "w_bit_err_ce": 2.5, "w_bit_kl": 2.2, "w_ambig_kl": 2.5, "w_esc_safe": 14.0, "w_sup11_util": 2.2, "w_neg_unif": 4.5, "w_neg_sup11": 20.0, "w_mix_safe": 10.0, "w_l2": 0.60, "pre_l2_mult": 3.0, "w_norm_bias": 3.0}),
        ("mlp_w2_util", "pre_and_classifier", {"steps": 600, "lr": 1.2e-3, "w_dom_ce": 2.5, "w_bit_ce": 1.2, "w_bit_err_ce": 2.5, "w_bit_kl": 1.8, "w_ambig_kl": 2.5, "w_esc_safe": 14.0, "w_sup11_util": 3.5, "w_neg_unif": 4.5, "w_neg_sup11": 20.0, "w_mix_safe": 10.0, "w_l2": 0.40, "pre_l2_mult": 2.5, "w_norm_bias": 3.0}),
    ]

    # Collect CAL positives indices for optional NLL temperature fitting strictly on frozen_cal
    cal_dom_lo, cal_dom_hi = payload["slice_ranges"]["cal_dom"]
    cal_bit_lo, cal_bit_hi = payload["slice_ranges"]["cal_bitext"]
    id2idx = {lbl: i for i, lbl in enumerate(STANDARD_INTENTS_46)}
    cal_pos_y = np.array(
        [id2idx[r["intent"]] for r in payload["rows"][cal_dom_lo:cal_dom_hi] + payload["rows"][cal_bit_lo:cal_bit_hi]],
        dtype=np.int64,
    )

    trained_models: List[Tuple[str, Dict[str, Any], np.ndarray]] = []
    for name, scope, cfg in configs:
        p = train_frozen_head_wave2(
            E_fit=E_fit, H_fit=H_fit, Z0_fit=Z0_fit, fit_rows=fit_rows,
            W0=W0, b0=b0, pre_W0=pre_W0, pre_b0=pre_b0,
            tau_vec=tau_vec, margin_vec=margin_vec, sup11_mask_np=sup11_mask_np,
            head_scope=scope, cfg=cfg, device=device,
        )
        Z_all = _compute_all_logits_np(payload, p, device)
        trained_models.append((name, p, Z_all))

        # Fit CAL NLL temperature T >= 1.0 strictly on frozen_cal positives
        cal_logits = np.vstack([Z_all[cal_dom_lo:cal_dom_hi], Z_all[cal_bit_lo:cal_bit_hi]])
        t_cal = round(float(fit_temperature_on_calibration_logits(cal_logits, cal_pos_y, min_temperature=1.0)), 4)

        for t_val, t_tag in ((1.0, "T1.0"), (t_cal, f"Tcal({t_cal:.2f})")):
            m = evaluate_all_splits(Z_all, payload, policy=policy, temperature=t_val)
            results.append({
                "name": f"{name}_{t_tag}",
                "family": scope,
                "T": t_val,
                "rej": "off",
                "dW": round(p["max_abs_dW"], 4),
                "dPre": round(p["max_abs_dPreW"], 4),
                "dB11": round(p["max_sup11_b_delta"], 4),
                "kpi": _score_summary(m),
                "metrics": m,
            })

        # Ablation: selective_rejector on T=1.0 (both logit_geometry_v1 and cls_l2_plus_logit_geometry_v1)
        for spec in ("logit_geometry_v1", "cls_l2_plus_logit_geometry_v1"):
            best_rej, _ = run_rejector_ablation(Z_all=Z_all, payload=payload, policy=policy, temperature=1.0, feature_spec=spec)
            results.append({
                "name": f"{name}+{'lgeom' if spec=='logit_geometry_v1' else 'clsl2'}",
                "family": f"{scope}+rej",
                "T": 1.0,
                "rej": f"{spec}@C{best_rej['c_val']},t={best_rej['threshold']}",
                "kpi": best_rej["kpi"],
                "metrics": best_rej["metrics"],
            })

    out_path = args.exp_dir / "wave2_results.json"
    out_path.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")

    print("\n=== WAVE 2 DEV/CAL SUMMARY (NO AUTOEVAL TOUCHED) ===")
    header = f"{'Name':<26} | {'T':>4} | {'Unsafe(d/c)':<11} | {'MeanDraft':>9} | {'MeanEsc':>7} | {'DomDev D/E/U':<14} | {'CalDom A/D/Un':<15} | {'BitDev':>6} | {'CalBit':>6} | {'NegLC(d/c)':<11}"
    print(header)
    print("-" * len(header))
    for r in results:
        k = r["kpi"]
        m = r["metrics"]
        u_str = f"{k['dev_unsafe']}/{k['cal_unsafe']}"
        dd_str = f"{k['dom_dev_corr_draft']:.3f}/{k['dom_dev_esc_rate']:.2f}/{m['dom_dev']['unsafe_drafts']}"
        cd_str = f"{k['cal_dom_acc']:.3f}/{k['cal_dom_corr_draft']:.3f}/{k['cal_dom_unsafe']}"
        nl_str = f"{k['neg_dev_low_conf']:.3f}/{k['cal_neg_low_conf']:.3f}"
        print(f"{r['name']:<26} | {r['T']:>4.2f} | {u_str:<11} | {k['mean_sup11_draft']:>9.4f} | {k['mean_esc_rate']:>7.4f} | {dd_str:<14} | {cd_str:<15} | {k['bit_dev_acc']:>6.4f} | {k['cal_bitext_acc']:>6.4f} | {nl_str:<11}")


if __name__ == "__main__":
    main()
