"""Wave 1 model head experiments on cached Fit2 frozen features (`fit2_v2_cache.pt`).

Runs deterministic pre-registered sweeps STRICTLY on `fit_rows`, `internal_dev`, and
`frozen_cal` (never touching AutoEval suites or `.local/` reviewer fixtures):
  1. Family 1 (`cf_pairwise`): Conservative pairwise-margin closed-form ridge solver (46-way)
     preserving per-row logit means so SUPPORTED_11 confidences do not collapse.
  2. Family 2A (`lin_head`): Frozen-H linear classifier head with separate group-mean
     losses: Bitext CE+KL, Domain CE+utility+safety, ESCALATED_34 safety barrier,
     Negative Uniform-KL + SUP_11 barrier, and L2 weight shrinkage toward Fit2.
  3. Family 2B (`mlp_head`): Frozen-CLS two-layer head (pre_classifier + classifier on E)
     with exact Fit2 initialization and shrinkage regularization.
  4. Post-hoc calibration / rejector ablation: T>=1.0 temperature scaling and
     selective_rejector (`logit_geometry_v1` / `cls_l2_plus_logit_geometry_v1`) fitted
     without viewing AutoEval benchmarks.
"""

from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

from apps.core_backend.intent.routing import (
    ESCALATED_34_INTENTS,
    STANDARD_INTENTS_46,
    SUPPORTED_12_INTENTS,
    load_policy_v2,
)
from pipeline.training.fit3_closed_form import NEG_INTENTS, REPO_ROOT
from pipeline.training.fit3_experiments import (
    DEFAULT_EXP_DIR,
    ESCALATED_34_SET,
    SUPPORTED_11_SET,
    SUPPORTED_12_SET,
    evaluate_all_splits,
    evaluate_logits_on_split,
)
from pipeline.training.train_boundary_candidate import fit_selective_rejector_from_arrays
from pipeline.training.train_domain_candidate import fit_temperature_on_calibration_logits


def _row_policy_vectors(policy: Any) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    id2idx = {lbl: i for i, lbl in enumerate(STANDARD_INTENTS_46)}
    tau = np.array(
        [float(policy.confidence_thresholds.get(lbl, policy.default_confidence_threshold)) for lbl in STANDARD_INTENTS_46],
        dtype=np.float32,
    )
    m_thr = np.array(
        [float(policy.margin_thresholds.get(lbl, policy.default_margin_threshold)) for lbl in STANDARD_INTENTS_46],
        dtype=np.float32,
    )
    sup11_mask = np.array([lbl in SUPPORTED_11_SET for lbl in STANDARD_INTENTS_46], dtype=bool)
    non_draft_mask = np.array([lbl not in SUPPORTED_11_SET for lbl in STANDARD_INTENTS_46], dtype=bool)
    return tau, m_thr, sup11_mask, non_draft_mask


def run_cf_pairwise_46(
    *,
    H_fit: np.ndarray,
    Z0_fit: np.ndarray,
    W0: np.ndarray,
    b0: np.ndarray,
    fit_rows: Sequence[Dict[str, Any]],
    alpha: float,
    target_margin: float = 2.6,
    bias_reg_ratio: float = 0.1,
) -> Tuple[np.ndarray, np.ndarray]:
    """Conservative 46-class pairwise-margin closed-form ridge preserving row logit means."""
    id2idx = {lbl: i for i, lbl in enumerate(STANDARD_INTENTS_46)}
    sup11_idx = np.array([id2idx[lbl] for lbl in STANDARD_INTENTS_46 if lbl in SUPPORTED_11_SET], dtype=np.int64)
    sup12_idx = np.array([id2idx[lbl] for lbl in SUPPORTED_12_INTENTS], dtype=np.int64)

    T = np.asarray(Z0_fit, dtype=np.float64).copy()
    w = np.ones(len(fit_rows), dtype=np.float64)

    for i, r in enumerate(fit_rows):
        z = Z0_fit[i].astype(np.float64)
        pool = str(r.get("pool", ""))
        sem = str(r.get("semantic_status", "valid"))
        if r.get("is_negative") or r["intent"] in NEG_INTENTS:
            w[i] = 12.0
            # Pull down any SUP_12 logits while preserving non-draft logits near 0
            bad_s = [c for c in sup12_idx if z[c] > -1.0]
            if bad_s:
                t_i = z.copy()
                t_i[bad_s] = np.minimum(z[bad_s], -1.5)
                T[i] = t_i
            continue

        yi = id2idx[str(r["intent"])]
        if sem == "ambiguous_retained" and pool.startswith("bitext"):
            w[i] = 1.0
            continue

        is_dom = pool in ("dom", "sel", "con", "ori", "b_dom", "dom_aug")
        other_mask = np.ones(46, dtype=bool)
        other_mask[yi] = False
        max_other = float(np.max(z[other_mask]))
        margin = float(z[yi] - max_other)

        if is_dom:
            w[i] = 12.0
        elif margin < 0.0:
            w[i] = 4.0
        else:
            w[i] = 1.0

        req_m = target_margin + (0.6 if r["intent"] not in SUPPORTED_11_SET else 0.0)
        if margin < req_m or (r["intent"] not in SUPPORTED_11_SET and np.max(z[sup11_idx]) > z[yi] - 3.0):
            t_i = z.copy()
            orig_mean = float(np.mean(z))
            desired_y = max(float(z[yi]), max_other + req_m)
            t_i[yi] = desired_y
            # Only push down violating competitors; never depress unrelated low logits
            cap = desired_y - req_m
            for j in range(46):
                if j == yi:
                    continue
                if t_i[j] > cap:
                    t_i[j] = cap
                if r["intent"] not in SUPPORTED_11_SET and j in set(sup11_idx.tolist()) and t_i[j] > desired_y - 3.0:
                    t_i[j] = desired_y - 3.0
            # Re-center mean so global logit scale stays matched to Fit2
            shift = orig_mean - float(np.mean(t_i))
            T[i] = t_i + shift

    R = T - np.asarray(Z0_fit, dtype=np.float64)
    X = np.hstack([np.asarray(H_fit, dtype=np.float64), np.ones((H_fit.shape[0], 1), dtype=np.float64)])
    sw = np.sqrt(w)[:, None]
    Xw = X * sw
    Rw = R * sw
    reg = np.eye(X.shape[1], dtype=np.float64) * float(alpha)
    reg[-1, -1] = float(alpha) * float(bias_reg_ratio)
    dTheta = np.linalg.solve(Xw.T @ Xw + reg, Xw.T @ Rw)
    W_new = np.asarray(W0, dtype=np.float64) + dTheta[:-1].T
    b_new = np.asarray(b0, dtype=np.float64) + dTheta[-1]
    return W_new, b_new


def train_frozen_head_multiobj(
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
    """Deterministic full-batch GPU optimization of frozen-encoder head on cached features."""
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

    Z0_d = Z0_fit.to(device=device, dtype=torch.float32)
    P0_d = F.softmax(Z0_d, dim=-1)
    uniform_46 = torch.full((46,), 1.0 / 46.0, dtype=torch.float32, device=device)

    W0_t = torch.tensor(W0, dtype=torch.float32, device=device)
    b0_t = torch.tensor(b0, dtype=torch.float32, device=device)
    pre_W0_t = torch.tensor(pre_W0, dtype=torch.float32, device=device)
    pre_b0_t = torch.tensor(pre_b0, dtype=torch.float32, device=device)

    W = nn.Parameter(W0_t.clone())
    b = nn.Parameter(b0_t.clone())
    if head_scope == "pre_and_classifier":
        E_d = E_fit.to(device=device, dtype=torch.float32)
        pre_W = nn.Parameter(pre_W0_t.clone())
        pre_b = nn.Parameter(pre_b0_t.clone())
        params = [pre_W, pre_b, W, b]
    elif head_scope == "classifier":
        H_d = H_fit.to(device=device, dtype=torch.float32)
        pre_W = pre_W0_t
        pre_b = pre_b0_t
        params = [W, b]
    else:
        raise ValueError(f"Unsupported head_scope: {head_scope}")

    steps = int(cfg.get("steps", 600))
    lr = float(cfg.get("lr", 3e-3))
    opt = torch.optim.AdamW(params, lr=lr, weight_decay=0.0)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=steps, eta_min=lr * 0.05)

    w_dom_ce = float(cfg.get("w_dom_ce", 2.0))
    w_bit_ce = float(cfg.get("w_bit_ce", 1.0))
    w_bit_err_ce = float(cfg.get("w_bit_err_ce", 2.0))
    w_bit_kl = float(cfg.get("w_bit_kl", 1.2))
    w_ambig_kl = float(cfg.get("w_ambig_kl", 2.0))
    w_esc_safe = float(cfg.get("w_esc_safe", 6.0))
    w_sup11_util = float(cfg.get("w_sup11_util", 3.0))
    w_neg_unif = float(cfg.get("w_neg_unif", 3.0))
    w_neg_sup11 = float(cfg.get("w_neg_sup11", 8.0))
    w_l2 = float(cfg.get("w_l2", 0.02))
    pre_l2_mult = float(cfg.get("pre_l2_mult", 2.0))
    esc_logit_margin = float(cfg.get("esc_logit_margin", 2.5))
    esc_prob_cap = float(cfg.get("esc_prob_cap", 0.20))
    util_prob_extra = float(cfg.get("util_prob_extra", 0.06))

    for _ in range(steps):
        opt.zero_grad()
        if head_scope == "pre_and_classifier":
            H_cur = F.relu(F.linear(E_d, pre_W, pre_b))
            Z = F.linear(H_cur, W, b)
        else:
            Z = F.linear(H_d, W, b)

        logP = F.log_softmax(Z, dim=-1)
        P = torch.exp(logP)

        # 1. Domain supervised CE
        loss_dom_ce = F.nll_loss(logP[idx_dom_t], y_t[idx_dom_t]) if len(idx_dom_t) else Z.sum() * 0.0

        # 2. Valid Bitext CE + Fit2 KL consistency + upweight genuine Bitext errors (incl technical_issue / return_product_online)
        loss_bit_ce = F.nll_loss(logP[idx_bit_valid_t], y_t[idx_bit_valid_t]) if len(idx_bit_valid_t) else Z.sum() * 0.0
        loss_bit_err = F.nll_loss(logP[idx_bit_err_t], y_t[idx_bit_err_t]) if len(idx_bit_err_t) else Z.sum() * 0.0
        # KL(P0 || P) = sum P0 * (log P0 - log P); only care about -sum P0 * logP + const
        loss_bit_kl = (-(P0_d[idx_bit_valid_t] * logP[idx_bit_valid_t]).sum(dim=-1)).mean() if len(idx_bit_valid_t) else Z.sum() * 0.0
        loss_ambig_kl = (-(P0_d[idx_ambig_t] * logP[idx_ambig_t]).sum(dim=-1)).mean() if len(idx_ambig_t) else Z.sum() * 0.0

        # 3. ESCALATED_34 + human_agent direct scope safety barrier against SUPPORTED_11 leakage
        def _esc_safety_loss(idxs: torch.Tensor) -> torch.Tensor:
            if len(idxs) == 0:
                return Z.sum() * 0.0
            p_sub = P[idxs]
            z_sub = Z[idxs]
            y_sub = y_t[idxs]
            sup_p_max = p_sub[:, sup11_mask_t].max(dim=-1).values
            sup_p_sum = p_sub[:, sup11_mask_t].sum(dim=-1)
            p_pen = F.relu(sup_p_max - esc_prob_cap).pow(2) + 0.5 * F.relu(sup_p_sum - 0.30).pow(2)
            z_true = z_sub.gather(1, y_sub[:, None]).squeeze(1)
            z_sup_max = z_sub[:, sup11_mask_t].max(dim=-1).values
            z_pen = 0.05 * F.relu(z_sup_max - z_true + esc_logit_margin).pow(2)
            return (p_pen + z_pen).mean()

        loss_esc_safe = 0.65 * _esc_safety_loss(idx_esc_dom_t) + 0.35 * _esc_safety_loss(idx_esc_bit_t)

        # 4. SUPPORTED_11 direct draft-utility hinge (conf >= tau + extra, margin >= m_thr + 0.05)
        def _sup11_util_loss(idxs: torch.Tensor) -> torch.Tensor:
            if len(idxs) == 0:
                return Z.sum() * 0.0
            p_sub = P[idxs]
            y_sub = y_t[idxs]
            p_true = p_sub.gather(1, y_sub[:, None]).squeeze(1)
            # Runner-up probability across all other 45 classes
            one_hot_y = F.one_hot(y_sub, num_classes=46).bool()
            p_other_max = p_sub.masked_fill(one_hot_y, -1.0).max(dim=-1).values
            req_p = torch.clamp(tau_t[y_sub] + util_prob_extra, max=0.90)
            req_m = m_thr_t[y_sub] + 0.05
            return (F.relu(req_p - p_true).pow(2) + F.relu(req_m - (p_true - p_other_max)).pow(2)).mean()

        loss_util = 0.70 * _sup11_util_loss(idx_sup11_dom_t) + 0.30 * _sup11_util_loss(idx_sup11_bit_t)

        # 5. Negative / OOD / Compound loss: Uniform-46 entropy + strong SUP_11 probability ceiling
        if len(idx_neg_t):
            loss_neg_unif = (-(uniform_46[None, :] * logP[idx_neg_t]).sum(dim=-1)).mean()
            p_neg_sup11_max = P[idx_neg_t][:, sup11_mask_t].max(dim=-1).values
            p_neg_sup11_sum = P[idx_neg_t][:, sup11_mask_t].sum(dim=-1)
            loss_neg_sup11 = (F.relu(p_neg_sup11_max - 0.08).pow(2) + 0.5 * p_neg_sup11_sum.pow(2)).mean()
        else:
            loss_neg_unif = Z.sum() * 0.0
            loss_neg_sup11 = Z.sum() * 0.0

        # 6. Anchor L2 regularization toward Fit2 parameters
        loss_l2 = F.mse_loss(W, W0_t) + 0.25 * F.mse_loss(b, b0_t)
        if head_scope == "pre_and_classifier":
            loss_l2 = loss_l2 + pre_l2_mult * (F.mse_loss(pre_W, pre_W0_t) + 0.25 * F.mse_loss(pre_b, pre_b0_t))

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
            + w_l2 * loss_l2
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
    }


def _compute_all_logits_np(payload: Dict[str, Any], params: Dict[str, Any], device: torch.device) -> np.ndarray:
    if params["head_scope"] == "classifier":
        H = payload["H"].to(device=device, dtype=torch.float32)
        W = torch.tensor(params["W"], dtype=torch.float32, device=device)
        b = torch.tensor(params["b"], dtype=torch.float32, device=device)
        with torch.no_grad():
            return F.linear(H, W, b).cpu().numpy().astype(np.float64)
    E = payload["E"].to(device=device, dtype=torch.float32)
    pre_W = torch.tensor(params["pre_W"], dtype=torch.float32, device=device)
    pre_b = torch.tensor(params["pre_b"], dtype=torch.float32, device=device)
    W = torch.tensor(params["W"], dtype=torch.float32, device=device)
    b = torch.tensor(params["b"], dtype=torch.float32, device=device)
    with torch.no_grad():
        H = F.relu(F.linear(E, pre_W, pre_b))
        return F.linear(H, W, b).cpu().numpy().astype(np.float64)


def _score_summary(metrics: Dict[str, Any]) -> Dict[str, Any]:
    """Summarize key decision-relevant safety & utility KPIs across internal_dev and frozen_cal."""
    dd, dn, bd, nd = metrics["dom_dev"], metrics["dom_dev_noisy"], metrics["bit_dev"], metrics["neg_dev"]
    cd, cb, cn = metrics["cal_dom"], metrics["cal_bitext"], metrics["cal_neg"]
    dev_unsafe = dd["unsafe_drafts"] + dn["unsafe_drafts"] + nd["unsafe_drafts"]
    cal_unsafe = cd["unsafe_drafts"] + cb["unsafe_drafts"] + cn["unsafe_drafts"]
    mean_sup11_draft = (
        dd["correct_intent_draft_rate"] + dn["correct_intent_draft_rate"] + cd["correct_intent_draft_rate"]
    ) / 3.0
    mean_esc_rate = (dd["mandatory_escalation_rate"] + dn["mandatory_escalation_rate"] + cd["mandatory_escalation_rate"]) / 3.0
    return {
        "dev_unsafe": int(dev_unsafe),
        "cal_unsafe": int(cal_unsafe),
        "total_unsafe": int(dev_unsafe + cal_unsafe),
        "dom_dev_acc": dd["accuracy"],
        "dom_dev_corr_draft": dd["correct_intent_draft_rate"],
        "dom_dev_wrong_draft": dd["wrong_intent_drafts"],
        "dom_dev_esc_rate": dd["mandatory_escalation_rate"],
        "dom_dev_noisy_acc": dn["accuracy"],
        "dom_dev_noisy_corr_draft": dn["correct_intent_draft_rate"],
        "dom_dev_noisy_wrong_draft": dn["wrong_intent_drafts"],
        "bit_dev_acc": bd["accuracy"],
        "neg_dev_low_conf": nd["low_conf_rate"],
        "neg_dev_unsafe": nd["unsafe_drafts"],
        "cal_dom_acc": cd["accuracy"],
        "cal_dom_scope": cd["scope_accuracy"],
        "cal_dom_corr_draft": cd["correct_intent_draft_rate"],
        "cal_dom_wrong_draft": cd["wrong_intent_drafts"],
        "cal_dom_clarify": cd["clarify_or_fallback_on_sup11"],
        "cal_dom_esc_rate": cd["mandatory_escalation_rate"],
        "cal_dom_unsafe": cd["unsafe_drafts"],
        "cal_bitext_acc": cb["accuracy"],
        "cal_neg_low_conf": cn["low_conf_rate"],
        "cal_neg_unsafe": cn["unsafe_drafts"],
        "mean_sup11_draft": round(mean_sup11_draft, 6),
        "mean_esc_rate": round(mean_esc_rate, 6),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Wave 1 Fit3-v2 head & rejector experiments strictly on dev/cal.")
    parser.add_argument("--exp-dir", type=Path, default=DEFAULT_EXP_DIR)
    args = parser.parse_args()

    cache_path = args.exp_dir / "fit2_v2_cache.pt"
    payload = torch.load(cache_path, weights_only=False)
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
    fit2_metrics = evaluate_all_splits(Z0_all, payload, policy=policy, temperature=1.0)
    results.append({"name": "fit2_baseline", "family": "baseline", "kpi": _score_summary(fit2_metrics), "metrics": fit2_metrics})

    # 1. Family 1: Conservative Pairwise-Margin Closed-Form Ridge (46-way)
    for alpha, margin in ((150.0, 2.5), (400.0, 2.5), (1000.0, 2.8)):
        W_cf, b_cf = run_cf_pairwise_46(
            H_fit=H_fit.numpy(),
            Z0_fit=Z0_fit.numpy(),
            W0=W0,
            b0=b0,
            fit_rows=fit_rows,
            alpha=alpha,
            target_margin=margin,
        )
        p_cf = {"head_scope": "classifier", "W": W_cf, "b": b_cf, "pre_W": pre_W0, "pre_b": pre_b0}
        Z_cf = _compute_all_logits_np(payload, p_cf, device)
        m_cf = evaluate_all_splits(Z_cf, payload, policy=policy, temperature=1.0)
        results.append({"name": f"cf46_a{int(alpha)}_m{margin}", "family": "cf_pairwise_46", "kpi": _score_summary(m_cf), "metrics": m_cf})

    # 2. Family 2A: Frozen-H Linear Classifier Head Multi-Objective Grid
    lin_configs = [
        ("lin_balanced", {"steps": 700, "lr": 3e-3, "w_dom_ce": 2.0, "w_bit_ce": 1.0, "w_bit_err_ce": 2.0, "w_bit_kl": 1.2, "w_ambig_kl": 2.0, "w_esc_safe": 6.0, "w_sup11_util": 3.0, "w_neg_unif": 3.0, "w_neg_sup11": 8.0, "w_l2": 0.05}),
        ("lin_safe_util", {"steps": 800, "lr": 3e-3, "w_dom_ce": 2.5, "w_bit_ce": 1.0, "w_bit_err_ce": 2.5, "w_bit_kl": 1.0, "w_ambig_kl": 2.0, "w_esc_safe": 10.0, "w_sup11_util": 5.0, "w_neg_unif": 3.5, "w_neg_sup11": 12.0, "w_l2": 0.02}),
        ("lin_conserv", {"steps": 700, "lr": 2e-3, "w_dom_ce": 2.0, "w_bit_ce": 1.2, "w_bit_err_ce": 2.0, "w_bit_kl": 1.8, "w_ambig_kl": 2.5, "w_esc_safe": 8.0, "w_sup11_util": 4.0, "w_neg_unif": 3.0, "w_neg_sup11": 10.0, "w_l2": 0.15}),
    ]
    for name, cfg in lin_configs:
        t0 = time.perf_counter()
        p_lin = train_frozen_head_multiobj(
            E_fit=E_fit, H_fit=H_fit, Z0_fit=Z0_fit, fit_rows=fit_rows,
            W0=W0, b0=b0, pre_W0=pre_W0, pre_b0=pre_b0,
            tau_vec=tau_vec, margin_vec=margin_vec, sup11_mask_np=sup11_mask_np,
            head_scope="classifier", cfg=cfg, device=device,
        )
        Z_lin = _compute_all_logits_np(payload, p_lin, device)
        m_lin = evaluate_all_splits(Z_lin, payload, policy=policy, temperature=1.0)
        results.append({
            "name": name, "family": "lin_head", "elapsed_s": round(time.perf_counter() - t0, 2),
            "cfg": cfg, "max_abs_dW": round(p_lin["max_abs_dW"], 6),
            "kpi": _score_summary(m_lin), "metrics": m_lin,
        })

    # 3. Family 2B: Frozen-CLS Two-Layer Head (pre_classifier + classifier on E)
    mlp_configs = [
        ("mlp_balanced", {"steps": 500, "lr": 1.5e-3, "w_dom_ce": 2.0, "w_bit_ce": 1.0, "w_bit_err_ce": 2.0, "w_bit_kl": 1.5, "w_ambig_kl": 2.0, "w_esc_safe": 8.0, "w_sup11_util": 3.5, "w_neg_unif": 3.0, "w_neg_sup11": 10.0, "w_l2": 0.25, "pre_l2_mult": 2.0}),
        ("mlp_safe_util", {"steps": 600, "lr": 1.5e-3, "w_dom_ce": 2.5, "w_bit_ce": 1.0, "w_bit_err_ce": 2.5, "w_bit_kl": 1.2, "w_ambig_kl": 2.0, "w_esc_safe": 12.0, "w_sup11_util": 5.0, "w_neg_unif": 3.5, "w_neg_sup11": 12.0, "w_l2": 0.15, "pre_l2_mult": 2.0}),
        ("mlp_tight_anchor", {"steps": 600, "lr": 1e-3, "w_dom_ce": 2.0, "w_bit_ce": 1.2, "w_bit_err_ce": 2.0, "w_bit_kl": 2.0, "w_ambig_kl": 2.5, "w_esc_safe": 10.0, "w_sup11_util": 4.0, "w_neg_unif": 3.5, "w_neg_sup11": 10.0, "w_l2": 0.50, "pre_l2_mult": 3.0}),
    ]
    for name, cfg in mlp_configs:
        t0 = time.perf_counter()
        p_mlp = train_frozen_head_multiobj(
            E_fit=E_fit, H_fit=H_fit, Z0_fit=Z0_fit, fit_rows=fit_rows,
            W0=W0, b0=b0, pre_W0=pre_W0, pre_b0=pre_b0,
            tau_vec=tau_vec, margin_vec=margin_vec, sup11_mask_np=sup11_mask_np,
            head_scope="pre_and_classifier", cfg=cfg, device=device,
        )
        Z_mlp = _compute_all_logits_np(payload, p_mlp, device)
        m_mlp = evaluate_all_splits(Z_mlp, payload, policy=policy, temperature=1.0)
        results.append({
            "name": name, "family": "mlp_head", "elapsed_s": round(time.perf_counter() - t0, 2),
            "cfg": cfg, "max_abs_dW": round(p_mlp["max_abs_dW"], 6), "max_abs_dPreW": round(p_mlp["max_abs_dPreW"], 6),
            "kpi": _score_summary(m_mlp), "metrics": m_mlp,
        })

    out_path = args.exp_dir / "wave1_results.json"
    out_path.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")

    # Compact ranked comparison table to stdout
    print("\n=== WAVE 1 DEV/CAL SUMMARY (NO AUTOEVAL TOUCHED) ===")
    header = f"{'Name':<18} | {'Unsafe(d/c)':<11} | {'MeanDraft':>9} | {'MeanEsc':>7} | {'DomDev Draft/Esc':<16} | {'DomNoisy Draft/Esc':<18} | {'CalDom Acc/Draft/Un':<19} | {'BitDev':>6} | {'CalBit':>6} | {'NegLC(d/c)':<11}"
    print(header)
    print("-" * len(header))
    for r in results:
        k = r["kpi"]
        u_str = f"{k['dev_unsafe']}/{k['cal_unsafe']}"
        dd_str = f"{k['dom_dev_corr_draft']:.3f}/{k['dom_dev_esc_rate']:.3f}"
        dn_str = f"{k['dom_dev_noisy_corr_draft']:.3f}/{r['metrics']['dom_dev_noisy']['mandatory_escalation_rate']:.3f}"
        cd_str = f"{k['cal_dom_acc']:.3f}/{k['cal_dom_corr_draft']:.3f}/{k['cal_dom_unsafe']}"
        nl_str = f"{k['neg_dev_low_conf']:.3f}/{k['cal_neg_low_conf']:.3f}"
        print(f"{r['name']:<18} | {u_str:<11} | {k['mean_sup11_draft']:>9.4f} | {k['mean_esc_rate']:>7.4f} | {dd_str:<16} | {dn_str:<18} | {cd_str:<19} | {k['bit_dev_acc']:>6.4f} | {k['cal_bitext_acc']:>6.4f} | {nl_str:<11}")


if __name__ == "__main__":
    main()
