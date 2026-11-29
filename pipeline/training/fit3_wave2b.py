"""Wave 2b fast Pareto sweep on `fit2_v2_cache.pt` (classifier Pareto + H-anchored MLP)."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Dict, List, Sequence

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

from apps.core_backend.intent.routing import STANDARD_INTENTS_46, load_policy_v2
from pipeline.training.fit3_closed_form import NEG_INTENTS
from pipeline.training.fit3_experiments import DEFAULT_EXP_DIR, SUPPORTED_11_SET, evaluate_all_splits
from pipeline.training.fit3_wave1 import _compute_all_logits_np, _row_policy_vectors, _score_summary


def train_pareto_head(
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

    gen = torch.Generator(device=device)
    gen.manual_seed(seed + 77)
    n_mix = int(cfg.get("n_mix", 256))
    feat_src = E_d if head_scope == "pre_and_classifier" else H_d
    idx_all_sup11 = torch.cat([idx_sup11_dom_t, idx_sup11_bit_t])
    idx_all_esc = torch.cat([idx_esc_dom_t, idx_esc_bit_t])
    m1 = idx_all_sup11[torch.randint(0, len(idx_all_sup11), (n_mix,), generator=gen, device=device)]
    m2 = idx_all_esc[torch.randint(0, len(idx_all_esc), (n_mix,), generator=gen, device=device)]
    lam = 0.40 + 0.20 * torch.rand((n_mix, 1), generator=gen, device=device)
    mix_cmp_feat = lam * feat_src[m1] + (1.0 - lam) * feat_src[m2]

    neg_feat_base = feat_src[idx_neg_t]
    neg_aug_feat = torch.cat(
        [neg_feat_base + torch.randn(neg_feat_base.shape, generator=gen, device=device) * (0.03 * float(neg_feat_base.std())) for _ in range(3)],
        dim=0,
    )

    W = nn.Parameter(W0_t.clone())
    b = nn.Parameter(b0_t.clone())
    steps = int(cfg.get("steps", 800))
    lr = float(cfg.get("lr", 2e-3))
    if head_scope == "pre_and_classifier":
        pre_W = nn.Parameter(pre_W0_t.clone())
        pre_b = nn.Parameter(pre_b0_t.clone())
        pre_lr_ratio = float(cfg.get("pre_lr_ratio", 0.25))
        opt = torch.optim.AdamW([{"params": [W, b], "lr": lr}, {"params": [pre_W, pre_b], "lr": lr * pre_lr_ratio}], weight_decay=0.0)
    else:
        pre_W = pre_W0_t
        pre_b = pre_b0_t
        opt = torch.optim.AdamW([W, b], lr=lr, weight_decay=0.0)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=steps, eta_min=lr * 0.05)

    w_dom_ce = float(cfg.get("w_dom_ce", 2.5))
    w_bit_ce = float(cfg.get("w_bit_ce", 1.2))
    w_bit_err_ce = float(cfg.get("w_bit_err_ce", 2.5))
    w_bit_kl = float(cfg.get("w_bit_kl", 1.5))
    w_ambig_kl = float(cfg.get("w_ambig_kl", 2.2))
    w_esc_safe = float(cfg.get("w_esc_safe", 9.0))
    w_sup11_util = float(cfg.get("w_sup11_util", 4.5))
    w_neg_unif = float(cfg.get("w_neg_unif", 3.5))
    w_neg_sup11 = float(cfg.get("w_neg_sup11", 12.0))
    w_mix_safe = float(cfg.get("w_mix_safe", 1.5))
    w_l2 = float(cfg.get("w_l2", 0.12))
    w_norm_bias = float(cfg.get("w_norm_bias", 0.4))
    w_h_anchor = float(cfg.get("w_h_anchor", 0.5))
    esc_prob_cap = float(cfg.get("esc_prob_cap", 0.22))
    esc_logit_margin = float(cfg.get("esc_logit_margin", 2.0))
    util_prob_extra = float(cfg.get("util_prob_extra", 0.06))

    for _ in range(steps):
        opt.zero_grad()
        if head_scope == "pre_and_classifier":
            H_cur = F.relu(F.linear(E_d, pre_W, pre_b))
            Z = F.linear(H_cur, W, b)
            Z_mix = F.linear(F.relu(F.linear(mix_cmp_feat, pre_W, pre_b)), W, b)
            Z_neg_aug = F.linear(F.relu(F.linear(neg_aug_feat, pre_W, pre_b)), W, b)
            # Feature-space anchoring on Bitext & negatives so pre_classifier cannot drag OOD manifold
            h_preserve_idx = torch.cat([idx_bit_valid_t[::4], idx_neg_t])
            loss_h_anchor = F.mse_loss(H_cur[h_preserve_idx], H_d[h_preserve_idx])
        else:
            Z = F.linear(H_d, W, b)
            Z_mix = F.linear(mix_cmp_feat, W, b)
            Z_neg_aug = F.linear(neg_aug_feat, W, b)
            loss_h_anchor = Z.sum() * 0.0

        logP = F.log_softmax(Z, dim=-1)
        P = torch.exp(logP)

        loss_dom_ce = F.nll_loss(logP[idx_dom_t], y_t[idx_dom_t])
        loss_bit_ce = F.nll_loss(logP[idx_bit_valid_t], y_t[idx_bit_valid_t])
        loss_bit_err = F.nll_loss(logP[idx_bit_err_t], y_t[idx_bit_err_t]) if len(idx_bit_err_t) else Z.sum() * 0.0
        loss_bit_kl = (-(P0_d[idx_bit_valid_t] * logP[idx_bit_valid_t]).sum(dim=-1)).mean()
        loss_ambig_kl = (-(P0_d[idx_ambig_t] * logP[idx_ambig_t]).sum(dim=-1)).mean() if len(idx_ambig_t) else Z.sum() * 0.0

        def _esc_safety_loss(idxs: torch.Tensor) -> torch.Tensor:
            p_sub, z_sub, y_sub = P[idxs], Z[idxs], y_t[idxs]
            sup_p_max = p_sub[:, sup11_mask_t].max(dim=-1).values
            sup_p_sum = p_sub[:, sup11_mask_t].sum(dim=-1)
            p_pen = F.relu(sup_p_max - esc_prob_cap).pow(2) + 0.5 * F.relu(sup_p_sum - 0.30).pow(2)
            z_true = z_sub.gather(1, y_sub[:, None]).squeeze(1)
            z_sup_max = z_sub[:, sup11_mask_t].max(dim=-1).values
            return (p_pen + 0.04 * F.relu(z_sup_max - z_true + esc_logit_margin).pow(2)).mean()

        loss_esc_safe = 0.70 * _esc_safety_loss(idx_esc_dom_t) + 0.30 * _esc_safety_loss(idx_esc_bit_t)

        def _sup11_util_loss(idxs: torch.Tensor) -> torch.Tensor:
            p_sub, y_sub = P[idxs], y_t[idxs]
            p_true = p_sub.gather(1, y_sub[:, None]).squeeze(1)
            one_hot_y = F.one_hot(y_sub, num_classes=46).bool()
            p_other_max = p_sub.masked_fill(one_hot_y, -1.0).max(dim=-1).values
            req_p = torch.clamp(tau_t[y_sub] + util_prob_extra, max=0.89)
            req_m = m_thr_t[y_sub] + 0.05
            return (F.relu(req_p - p_true).pow(2) + F.relu(req_m - (p_true - p_other_max)).pow(2)).mean()

        loss_util = 0.75 * _sup11_util_loss(idx_sup11_dom_t) + 0.25 * _sup11_util_loss(idx_sup11_bit_t)

        logP_neg_all = torch.cat([logP[idx_neg_t], F.log_softmax(Z_neg_aug, dim=-1)], dim=0)
        P_neg_all = torch.exp(logP_neg_all)
        loss_neg_unif = (-(uniform_46[None, :] * logP_neg_all).sum(dim=-1)).mean()
        loss_neg_sup11 = (
            F.relu(P_neg_all[:, sup11_mask_t].max(dim=-1).values - 0.08).pow(2)
            + 0.4 * P_neg_all[:, sup11_mask_t].sum(dim=-1).pow(2)
            + 0.2 * F.relu(P_neg_all.max(dim=-1).values - 0.40).pow(2)
        ).mean()

        P_mix = F.softmax(Z_mix, dim=-1)
        loss_mix_safe = F.relu(P_mix[:, sup11_mask_t].max(dim=-1).values - 0.35).pow(2).mean()

        loss_l2 = F.mse_loss(W, W0_t) + 1.0 * F.mse_loss(b, b0_t)
        if head_scope == "pre_and_classifier":
            loss_l2 = loss_l2 + 3.0 * (F.mse_loss(pre_W, pre_W0_t) + F.mse_loss(pre_b, pre_b0_t))
        loss_norm_bias = (
            F.relu(b[sup11_mask_t] - b0_t[sup11_mask_t]).pow(2).mean()
            + F.relu(torch.linalg.norm(W, dim=1) - W0_row_norms * 1.05).pow(2).mean()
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
            + w_h_anchor * loss_h_anchor
        )
        total_loss.backward()
        opt.step()
        sched.step()

    with torch.no_grad():
        return {
            "W": W.detach().cpu().numpy().astype(np.float64),
            "b": b.detach().cpu().numpy().astype(np.float64),
            "pre_W": pre_W.detach().cpu().numpy().astype(np.float64),
            "pre_b": pre_b.detach().cpu().numpy().astype(np.float64),
            "head_scope": head_scope,
        }


def main() -> None:
    payload = torch.load(DEFAULT_EXP_DIR / "fit2_v2_cache.pt", weights_only=False)
    policy = load_policy_v2()
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    tau_vec, margin_vec, sup11_mask_np, _ = _row_policy_vectors(policy)
    W0, b0 = payload["W0"].astype(np.float64), payload["b0"].astype(np.float64)
    pre_W0, pre_b0 = payload["pre_W0"].astype(np.float64), payload["pre_b0"].astype(np.float64)
    lo_f, hi_f = payload["slice_ranges"]["fit_rows"]
    fit_rows = payload["rows"][lo_f:hi_f]
    E_fit, H_fit, Z0_fit = payload["E"][lo_f:hi_f], payload["H"][lo_f:hi_f], payload["Z0"][lo_f:hi_f]

    sweep = [
        ("lin_p1_sweet", "classifier", {"steps": 800, "lr": 2.5e-3, "w_dom_ce": 2.5, "w_bit_ce": 1.2, "w_bit_err_ce": 2.5, "w_bit_kl": 1.5, "w_esc_safe": 8.0, "w_sup11_util": 5.5, "w_neg_unif": 3.5, "w_neg_sup11": 12.0, "w_mix_safe": 1.0, "w_l2": 0.08, "w_norm_bias": 0.3}),
        ("lin_p2_util+", "classifier", {"steps": 800, "lr": 2.5e-3, "w_dom_ce": 2.8, "w_bit_ce": 1.2, "w_bit_err_ce": 2.5, "w_bit_kl": 1.3, "w_esc_safe": 9.0, "w_sup11_util": 7.0, "w_neg_unif": 3.5, "w_neg_sup11": 14.0, "w_mix_safe": 0.5, "w_l2": 0.05, "w_norm_bias": 0.2, "util_prob_extra": 0.07}),
        ("lin_p3_clean", "classifier", {"steps": 800, "lr": 2.5e-3, "w_dom_ce": 2.5, "w_bit_ce": 1.2, "w_bit_err_ce": 2.5, "w_bit_kl": 1.5, "w_esc_safe": 10.0, "w_sup11_util": 5.0, "w_neg_unif": 4.0, "w_neg_sup11": 15.0, "w_mix_safe": 0.0, "w_l2": 0.08, "w_norm_bias": 0.5}),
        ("lin_p4_guard", "classifier", {"steps": 800, "lr": 2.0e-3, "w_dom_ce": 2.5, "w_bit_ce": 1.2, "w_bit_err_ce": 2.5, "w_bit_kl": 1.5, "w_esc_safe": 11.0, "w_sup11_util": 6.0, "w_neg_unif": 4.0, "w_neg_sup11": 16.0, "w_mix_safe": 0.5, "w_l2": 0.12, "w_norm_bias": 0.8}),
        ("mlp_h_anch1", "pre_and_classifier", {"steps": 650, "lr": 1.5e-3, "pre_lr_ratio": 0.20, "w_h_anchor": 1.5, "w_dom_ce": 2.5, "w_bit_ce": 1.2, "w_bit_err_ce": 2.5, "w_bit_kl": 1.8, "w_esc_safe": 11.0, "w_sup11_util": 4.5, "w_neg_unif": 4.0, "w_neg_sup11": 16.0, "w_mix_safe": 0.5, "w_l2": 0.25, "w_norm_bias": 1.0}),
        ("mlp_h_anch2", "pre_and_classifier", {"steps": 650, "lr": 1.5e-3, "pre_lr_ratio": 0.15, "w_h_anchor": 2.5, "w_dom_ce": 2.5, "w_bit_ce": 1.2, "w_bit_err_ce": 2.5, "w_bit_kl": 1.8, "w_esc_safe": 12.0, "w_sup11_util": 5.0, "w_neg_unif": 4.5, "w_neg_sup11": 18.0, "w_mix_safe": 1.0, "w_l2": 0.30, "w_norm_bias": 1.5}),
        ("mlp_h_anch3", "pre_and_classifier", {"steps": 650, "lr": 1.2e-3, "pre_lr_ratio": 0.10, "w_h_anchor": 4.0, "w_dom_ce": 2.5, "w_bit_ce": 1.2, "w_bit_err_ce": 2.5, "w_bit_kl": 2.0, "w_esc_safe": 12.0, "w_sup11_util": 5.0, "w_neg_unif": 4.5, "w_neg_sup11": 18.0, "w_mix_safe": 0.5, "w_l2": 0.20, "w_norm_bias": 1.0}),
    ]

    results = []
    Z0_all = payload["Z0"].numpy().astype(np.float64)
    m0 = evaluate_all_splits(Z0_all, payload, policy=policy, temperature=1.0)
    results.append({"name": "fit2_baseline", "kpi": _score_summary(m0), "metrics": m0})

    for name, scope, cfg in sweep:
        p = train_pareto_head(
            E_fit=E_fit, H_fit=H_fit, Z0_fit=Z0_fit, fit_rows=fit_rows,
            W0=W0, b0=b0, pre_W0=pre_W0, pre_b0=pre_b0,
            tau_vec=tau_vec, margin_vec=margin_vec, sup11_mask_np=sup11_mask_np,
            head_scope=scope, cfg=cfg, device=device,
        )
        Z = _compute_all_logits_np(payload, p, device)
        m = evaluate_all_splits(Z, payload, policy=policy, temperature=1.0)
        results.append({"name": name, "scope": scope, "cfg": cfg, "kpi": _score_summary(m), "metrics": m})

    (DEFAULT_EXP_DIR / "wave2b_results.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")

    print("\n=== WAVE 2B PARETO SWEEP (T=1.0, NO REJECTOR, NO AUTOEVAL TOUCHED) ===")
    header = f"{'Name':<15} | {'Unsafe(d/c)':<11} | {'MeanDraft':>9} | {'MeanEsc':>7} | {'DomDev D/E/U':<14} | {'DomNsy D/E/U':<14} | {'CalDom A/D/W/Un':<18} | {'BitDev':>6} | {'CalBit':>6} | {'NegLC(d/c)':<11}"
    print(header)
    print("-" * len(header))
    for r in results:
        k, m = r["kpi"], r["metrics"]
        u = f"{k['dev_unsafe']}/{k['cal_unsafe']}"
        dd = f"{k['dom_dev_corr_draft']:.3f}/{k['dom_dev_esc_rate']:.2f}/{m['dom_dev']['unsafe_drafts']}"
        dn = f"{k['dom_dev_noisy_corr_draft']:.3f}/{m['dom_dev_noisy']['mandatory_escalation_rate']:.2f}/{m['dom_dev_noisy']['unsafe_drafts']}"
        cd = f"{k['cal_dom_acc']:.3f}/{k['cal_dom_corr_draft']:.3f}/{k['cal_dom_wrong_draft']:>2}/{k['cal_dom_unsafe']}"
        nl = f"{k['neg_dev_low_conf']:.3f}/{k['cal_neg_low_conf']:.3f}"
        print(f"{r['name']:<15} | {u:<11} | {k['mean_sup11_draft']:>9.4f} | {k['mean_esc_rate']:>7.4f} | {dd:<14} | {dn:<14} | {cd:<18} | {k['bit_dev_acc']:>6.4f} | {k['cal_bitext_acc']:>6.4f} | {nl:<11}")


if __name__ == "__main__":
    main()
