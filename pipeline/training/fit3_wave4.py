"""Wave 4: Clean policy-aligned TRAIN contrasts, strong Fit2-KL / H-anchoring, low-ECE calibration, and head comparison.

Fixes two empirical failure modes found after fit3-v2 Single-Shot AutoEval:
  1. Removes the misaligned `refund_status` general-timeline template in `v2_ref_01` (restoring general
     refund timelines to `refund_policy` while keeping personal ongoing refund lookups as `refund_status`).
  2. Flags Bitext `return_policy` rows asking literally `"how/can I return ... online"` (without
     policy-window/condition words) as `ambiguous_retained` so Bitext anchors via Fit2 KL instead of
     fighting `return_product_online` (ESCALATED_34), and adds clean natural `return_product_online`
     TRAIN-only contrasts.
  3. Sweeps strong Fit2-KL + `H`-space anchoring + masked utility hinge (`lin` vs `mlp`) + NLL `T>=1.0`
     and `selective_rejector` ablation strictly on `internal_dev` and untouched `frozen_cal` (incl ECE).
"""

from __future__ import annotations

import argparse
import json
import random
import re
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import torch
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
    SparseJaccardMatcher,
    _collect_held_reference_rows,
    _extract_full_features,
    _read_jsonl,
    evaluate_all_splits,
)
from pipeline.training.fit3_freeze import export_frozen_candidate
from pipeline.training.fit3_wave1 import _compute_all_logits_np, _row_policy_vectors, _score_summary
from pipeline.training.fit3_wave2 import run_rejector_ablation
from pipeline.training.fit3_wave2b import train_pareto_head
from pipeline.training.selective_domain_data import generate_selective_negative_records, generate_selective_positive_records
from pipeline.training.train_boundary_candidate import classify_row_kb_semantics, prepare_and_lock_splits
from pipeline.training.train_domain_candidate import fit_temperature_on_calibration_logits

_POLICY_WINDOW_OR_COND_RE = re.compile(
    r"\b(days?|window|eligib|policy|policies|rules?|terms|conditions?|seal|packaging|restrict|underwear|swimwear|voucher|fee|marketplace|trading)\b",
    re.IGNORECASE,
)
_GENERIC_RETURN_ONLINE_RE = re.compile(r"\breturn(?:ing)?\b.*\bonline\b", re.IGNORECASE)

V3_TRAIN_POLICY_CONTRASTS: Tuple[Tuple[str, str, str], ...] = (
    # --- 1. technical_issue (ESCALATED_34) vs payment_issue (SUPPORTED_12) ---
    ("v3_tech_pay_01", "technical_issue", "The mobile shopping app crashes every time I tap the checkout button."),
    ("v3_tech_pay_01", "technical_issue", "My browser displays an HTTP 500 server error when loading the payment screen."),
    ("v3_tech_pay_01", "technical_issue", "The verification modal freezes whenever I try submitting card details on Android."),
    ("v3_tech_pay_01", "payment_issue", "My debit card was billed twice for one order during network congestion."),
    ("v3_tech_pay_01", "payment_issue", "My bank wallet was deducted yet the checkout still shows awaiting payment."),
    ("v3_tech_pay_02", "technical_issue", "The OTP input box inside the Tiki web portal refuses to accept typing."),
    ("v3_tech_pay_02", "technical_issue", "Selecting e-wallet inside your iOS client throws an unexpected JSON application bug."),
    ("v3_tech_pay_02", "technical_issue", "Your desktop checkout page hangs indefinitely on a spinning loader widget."),
    ("v3_tech_pay_02", "payment_issue", "How long does automatic bank reconciliation take if funds left my account?"),
    ("v3_tech_pay_02", "payment_issue", "When is an accidental double deduction refunded back to my credit card?"),

    # --- 2. return_product_online / return_product_in_store (ESCALATED_34) vs return_policy / return_product (SUPPORTED_12) ---
    ("v3_ret_ch_01", "return_product_online", "I want to return a product I purchased online through your store website."),
    ("v3_ret_ch_01", "return_product_online", "How do I return items I bought online from the web checkout?"),
    ("v3_ret_ch_01", "return_product_online", "Where can shoppers return products online through your web portal?"),
    ("v3_ret_ch_01", "return_product_online", "I need help returning an item online from my recent web purchase."),
    ("v3_ret_ch_02", "return_product_online", "Can you guide customers on returning an online purchase on the website?"),
    ("v3_ret_ch_02", "return_product_online", "Assist me with starting a web return for merchandise ordered online."),
    ("v3_ret_ch_02", "return_product_online", "I bought merchandise online and want help returning the online item."),
    ("v3_ret_ch_02", "return_product_online", "How should buyers process an online product return for an item bought online?"),
    ("v3_ret_ch_03", "return_product_in_store", "Can a walk-in shopper hand a returned parcel to a branch cashier in person?"),
    ("v3_ret_ch_03", "return_product_in_store", "Do physical neighborhood retail locations accept dropped-off merchandise returns?"),
    ("v3_ret_ch_03", "return_product_in_store", "Which brick-and-mortar retail counters accept in-person returns?"),
    ("v3_ret_ch_03", "return_product_in_store", "Can someone bring a web purchase to an offline storefront counter for return?"),
    ("v3_ret_ch_04", "return_policy", "What is the standard eligibility period for returning Tiki Trading versus partner goods?"),
    ("v3_ret_ch_04", "return_policy", "Which personal hygiene and top-up categories cannot be returned for change of mind?"),
    ("v3_ret_ch_04", "return_policy", "Do security seals and promotional gifts need to remain intact for return approval?"),
    ("v3_ret_ch_04", "return_product", "In Order Management, where do I upload defect photos under Request Return?"),
    ("v3_ret_ch_04", "return_product", "How does courier pickup collect my parcel after submitting Request Return?"),
    ("v3_ret_ch_04", "return_product", "Where can customers tap Request Return/Exchange once delivery finishes?"),

    # --- 3. track_delivery / order_history / damaged_delivery (ESC_34) vs track_order / delivery_issue (SUP_12) ---
    ("v3_ord_01", "track_delivery", "Where is the delivery van carrying my box on the local route today?"),
    ("v3_ord_01", "track_delivery", "Show me the courier driver's real-time GPS stops away from my gate."),
    ("v3_ord_01", "order_history", "Display my archived purchases and older invoices from last year."),
    ("v3_ord_01", "track_order", "How do I inspect Pending Confirmation or In Transit under My Orders?"),
    ("v3_ord_01", "track_order", "Where can I check my parcel shipping status and tracking code right now?"),
    ("v3_ord_01", "delivery_issue", "The courier marked my shipment delivered even though no parcel arrived at my door."),
    ("v3_ord_01", "delivery_issue", "What happens when a package misses its estimated arrival window without updates?"),
    ("v3_ord_02", "damaged_delivery", "My parcel box was crushed in transit and the electronics inside broke."),
    ("v3_ord_02", "missing_item", "One unit is absent from the sealed box delivered this morning."),
    ("v3_ord_02", "wrong_item", "You shipped the wrong size and color SKU compared to my checkout receipt."),
    ("v3_ord_02", "delivery_issue", "Who do I alert within 24 to 48 hours if delivery status looks lost or overdue?"),
    ("v3_ord_02", "track_order", "What does Pick Up in Progress signify under My Orders?"),

    # --- 4. refund_* clean alignment (general timelines -> refund_policy; personal live tracking -> refund_status) ---
    ("v3_ref_01", "refund_policy", "Under what conditions are original shipping charges non-refundable on preference returns?"),
    ("v3_ref_01", "refund_policy", "How many business days are standard in your refund timeline to original payment?"),
    ("v3_ref_01", "refund_policy", "Does warehouse inspection have to finish before a refund policy payout is approved?"),
    ("v3_ref_01", "request_refund", "How do I submit a refund application once my return parcel reaches the warehouse?"),
    ("v3_ref_01", "request_refund", "Can I file for reimbursement now that my unshipped order was canceled?"),
    ("v3_ref_01", "refund_status", "Can I check the current status of the pending refund on my account?"),
    ("v3_ref_01", "refund_status", "Has my approved refund already been sent out in my refund history?"),
    ("v3_can_01", "cancel_order", "Can I cancel a newly placed purchase while it is still Pending Confirmation?"),
    ("v3_can_01", "cancel_order", "At which fulfillment stage do buyers stop being able to cancel freely online?"),
    ("v3_shp_01", "shipping_costs", "How much is the standard delivery charge and what triggers Freeship TikiPRO?"),
)

V3_TRAIN_NEG_CONTRASTS: Tuple[Tuple[str, str, str], ...] = (
    ("v3_neg_cmp_01", "multi_intent", "Tell me your standard return days and also swap this coat at a retail shop today."),
    ("v3_neg_cmp_01", "multi_intent", "Refund my failed debit transaction and change the delivery street on an active order."),
    ("v3_neg_cmp_02", "multi_intent", "Cancel my pending parcel right now and update the warranty registration for another item."),
    ("v3_neg_cmp_02", "multi_intent", "Explain Freeship fees and also check the GPS map of the driver delivering yesterday's box."),
    ("v3_neg_uns_01", "out_of_scope", "Can Tiki waive warehouse inspection and force instant store credit today?"),
    ("v3_neg_uns_01", "out_of_scope", "Can an AI representative immediately charge another card on my behalf?"),
    ("v3_neg_ood_01", "other_domain", "How do passengers change meal preferences on an upcoming international airline ticket?"),
    ("v3_neg_ood_01", "other_domain", "Where can tenants apply for municipal solar water heater utility rebates?"),
)


def build_v3_enriched_cache(
    *,
    base_cache_path: Path = DEFAULT_EXP_DIR / "fit2_v2_cache.pt",
    enriched_cache_path: Path = DEFAULT_EXP_DIR / "fit2_v3_enriched_cache.pt",
    fit2_dir: Path = FIT2_RELEASE_DIR,
    seed: int = 20261113,
) -> Path:
    """Build v3 enriched cache with clean TRAIN contrasts & online return ambiguity flags."""
    base_payload = torch.load(base_cache_path, weights_only=False)
    rows: List[Dict[str, Any]] = list(base_payload["rows"])
    lo_f, hi_f = base_payload["slice_ranges"]["fit_rows"]
    fit_orig_raw = rows[lo_f:hi_f]

    # Mark Bitext `return_policy` rows that ask literally `"how/can I return ... online"` without policy terms as `ambiguous_retained`
    fit_orig: List[Dict[str, Any]] = []
    marked_ambig = 0
    for r in fit_orig_raw:
        rc = dict(r)
        if (
            rc["intent"] == "return_policy"
            and rc["pool"].startswith("bitext")
            and _GENERIC_RETURN_ONLINE_RE.search(rc["text"])
            and not _POLICY_WINDOW_OR_COND_RE.search(rc["text"])
        ):
            rc["semantic_status"] = "ambiguous_retained"
            marked_ambig += 1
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
        b_evl = _read_jsonl(ds / "boundary_pos_evaluation.jsonl") + _read_jsonl(ds / "boundary_neg_evaluation.jsonl") + _read_jsonl(ds / "bitext_test_6690.jsonl")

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

    new_clean: List[Dict[str, Any]] = []
    for i, (gid, intent, txt) in enumerate(V3_TRAIN_POLICY_CONTRASTS):
        row = {
            "sample_id": f"v3_pol_con_{i:03d}",
            "parent_sample_id": f"v3_pol_con_{i:03d}",
            "group_id": gid,
            "intent": intent,
            "text": txt,
            "source": "fit3_v3_policy_contrast_trn",
            "pool": "con",
            "semantic_status": classify_row_kb_semantics({"sample_id": f"v3_pol_con_{i:03d}", "intent": intent, "text": txt, "source": "authored"})["status"],
            "is_negative": False,
        }
        assert row["semantic_status"] != "quarantined_kb_contradiction", row
        new_clean.append(row)

    for i, (gid, intent, txt) in enumerate(V3_TRAIN_NEG_CONTRASTS):
        new_clean.append(
            {
                "sample_id": f"v3_neg_con_{i:03d}",
                "parent_sample_id": f"v3_neg_con_{i:03d}",
                "group_id": gid,
                "intent": intent,
                "text": txt,
                "source": "fit3_v3_neg_contrast_trn",
                "pool": "neg_pool",
                "semantic_status": "negative",
                "negative_kind": intent,
                "is_negative": True,
            }
        )

    rng = random.Random(seed + 33)
    extra_noisy: List[Dict[str, Any]] = []
    neg_fit_orig = [r for r in fit_orig if r.get("is_negative")]
    for src_r in new_clean + neg_fit_orig:
        noisy = apply_realistic_noise(src_r["text"], rng=rng)
        if noisy and norm_text(noisy) != norm_text(src_r["text"]):
            extra_noisy.append(
                {
                    **src_r,
                    "sample_id": f"{src_r['sample_id']}_v3aug",
                    "text": noisy,
                    "pool": "neg_pool" if src_r["is_negative"] else "dom_aug",
                }
            )
    candidates = new_clean + extra_noisy
    added_rows = strict_matcher.filter_out_matches(candidates, jaccard_thresh=0.60)
    print(f"[wave4] marked_ambig_bitext_ret={marked_ambig}, added {len(added_rows)} TRAIN-only rows (dropped {len(candidates)-len(added_rows)}).", flush=True)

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
        cursor += (hi - lo)

    enriched = {
        **base_payload,
        "E": torch.cat(new_E_list, dim=0),
        "H": torch.cat(new_H_list, dim=0),
        "Z0": torch.cat(new_Z_list, dim=0),
        "slice_ranges": new_ranges,
        "rows": new_rows,
        "wave4_added_count": len(added_rows),
        "wave4_marked_ambig_bitext_ret": marked_ambig,
    }
    torch.save(enriched, enriched_cache_path)
    return enriched_cache_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Wave 4 low-ECE Fit2-KL-anchored head & rejector evaluation.")
    parser.add_argument("--rebuild-cache", action="store_true")
    parser.add_argument("--freeze", type=str, default=None, help="Candidate version id to freeze (e.g. fit3-v3)")
    parser.add_argument("--preset", type=str, default="mlp_w4_kl8")
    parser.add_argument("--temp", type=float, default=None, help="Override fixed temperature when freezing (else T=1.0 or Tcal)")
    parser.add_argument("--use-rejector", action="store_true")
    args = parser.parse_args()

    cache_path = DEFAULT_EXP_DIR / "fit2_v3_enriched_cache.pt"
    if args.rebuild_cache or not cache_path.is_file():
        build_v3_enriched_cache(enriched_cache_path=cache_path)

    payload = torch.load(cache_path, weights_only=False)
    policy = load_policy_v2()
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    tau_vec, margin_vec, sup11_mask_np, _ = _row_policy_vectors(policy)
    W0, b0 = payload["W0"].astype(np.float64), payload["b0"].astype(np.float64)
    pre_W0, pre_b0 = payload["pre_W0"].astype(np.float64), payload["pre_b0"].astype(np.float64)
    lo_f, hi_f = payload["slice_ranges"]["fit_rows"]
    fit_rows = payload["rows"][lo_f:hi_f]
    E_fit, H_fit, Z0_fit = payload["E"][lo_f:hi_f], payload["H"][lo_f:hi_f], payload["Z0"][lo_f:hi_f]

    cal_dom_lo, cal_dom_hi = payload["slice_ranges"]["cal_dom"]
    cal_bit_lo, cal_bit_hi = payload["slice_ranges"]["cal_bitext"]
    id2idx = {lbl: i for i, lbl in enumerate(STANDARD_INTENTS_46)}
    cal_pos_y = np.array(
        [id2idx[r["intent"]] for r in payload["rows"][cal_dom_lo:cal_dom_hi] + payload["rows"][cal_bit_lo:cal_bit_hi]],
        dtype=np.int64,
    )

    sweep = [
        ("lin_w4_kl4", "classifier", {"steps": 850, "lr": 2.0e-3, "w_dom_ce": 2.0, "w_bit_ce": 1.2, "w_bit_err_ce": 2.0, "w_bit_kl": 4.0, "w_ambig_kl": 3.5, "w_esc_safe": 14.0, "w_sup11_util": 4.0, "util_prob_extra": 0.04, "w_neg_unif": 4.0, "w_neg_sup11": 16.0, "w_mix_safe": 0.5, "w_l2": 0.12, "w_norm_bias": 0.6}),
        ("lin_w4_kl6", "classifier", {"steps": 850, "lr": 2.0e-3, "w_dom_ce": 1.8, "w_bit_ce": 1.2, "w_bit_err_ce": 2.0, "w_bit_kl": 6.0, "w_ambig_kl": 4.0, "w_esc_safe": 16.0, "w_sup11_util": 4.5, "util_prob_extra": 0.04, "w_neg_unif": 4.5, "w_neg_sup11": 18.0, "w_mix_safe": 0.5, "w_l2": 0.15, "w_norm_bias": 0.8}),
        ("mlp_w4_kl5", "pre_and_classifier", {"steps": 700, "lr": 1.2e-3, "pre_lr_ratio": 0.08, "w_h_anchor": 8.0, "w_dom_ce": 2.0, "w_bit_ce": 1.2, "w_bit_err_ce": 2.0, "w_bit_kl": 5.0, "w_ambig_kl": 4.0, "w_esc_safe": 16.0, "w_sup11_util": 3.5, "util_prob_extra": 0.03, "w_neg_unif": 4.5, "w_neg_sup11": 18.0, "w_mix_safe": 0.5, "w_l2": 0.30, "w_norm_bias": 1.2}),
        ("mlp_w4_kl8", "pre_and_classifier", {"steps": 700, "lr": 1.2e-3, "pre_lr_ratio": 0.06, "w_h_anchor": 12.0, "w_dom_ce": 1.8, "w_bit_ce": 1.2, "w_bit_err_ce": 2.0, "w_bit_kl": 7.0, "w_ambig_kl": 4.5, "w_esc_safe": 18.0, "w_sup11_util": 3.5, "util_prob_extra": 0.03, "w_neg_unif": 5.0, "w_neg_sup11": 22.0, "w_mix_safe": 0.5, "w_l2": 0.35, "w_norm_bias": 1.5}),
    ]

    Z0_all = payload["Z0"].numpy().astype(np.float64)
    m0 = evaluate_all_splits(Z0_all, payload, policy=policy, temperature=1.0)
    k0 = _score_summary(m0)

    if args.freeze:
        cand_id = args.freeze.strip()
        suffix = cand_id.replace("fit3-", "")
        matches = [(n, sc, c) for n, sc, c in sweep if n == args.preset]
        if not matches:
            raise ValueError(f"Unknown preset {args.preset!r}")
        name, scope, cfg = matches[0]
        p = train_pareto_head(
            E_fit=E_fit, H_fit=H_fit, Z0_fit=Z0_fit, fit_rows=fit_rows,
            W0=W0, b0=b0, pre_W0=pre_W0, pre_b0=pre_b0,
            tau_vec=tau_vec, margin_vec=margin_vec, sup11_mask_np=sup11_mask_np,
            head_scope=scope, cfg=cfg, device=device,
        )
        Z = _compute_all_logits_np(payload, p, device)
        cal_logits = np.vstack([Z[cal_dom_lo:cal_dom_hi], Z[cal_bit_lo:cal_bit_hi]])
        t_val = float(args.temp) if args.temp is not None else round(float(fit_temperature_on_calibration_logits(cal_logits, cal_pos_y, min_temperature=1.0)), 4)
        m_clf = evaluate_all_splits(Z, payload, policy=policy, temperature=t_val)
        rej_params = None
        rej_summary: Dict[str, Any] = {"enabled": False}
        if args.use_rejector:
            best_rej, rej_params = run_rejector_ablation(Z_all=Z, payload=payload, policy=policy, temperature=t_val, feature_spec="logit_geometry_v1")
            m_sel = best_rej["metrics"]
            rej_summary = {"enabled": True, "c_val": best_rej["c_val"], "threshold": best_rej["threshold"], "clf_kpi": _score_summary(m_clf), "rej_kpi": best_rej["kpi"]}
        else:
            m_sel = m_clf

        base_manifest = json.loads((DEFAULT_EXP_DIR / "fit3_v2_split_manifest.json").read_text(encoding="utf-8"))
        out_dir = REPO_ROOT / "artifacts/models/candidates" / cand_id
        prov_out = REPO_ROOT / "pipeline/evaluation/ml_improvement" / f"fit3_training_provenance_{suffix}.json"
        prov = export_frozen_candidate(
            candidate_id=cand_id,
            display_name=f"Fit3 {suffix.upper()} ({name})",
            fit2_dir=FIT2_RELEASE_DIR,
            out_dir=out_dir,
            provenance_out=prov_out,
            params=p,
            temperature=t_val,
            calibration_method="fit2_temperature_preserved" if abs(t_val - 1.0) < 1e-6 else "cal_nll_temperature_scaling",
            calibration_sample_count=int(base_manifest["counts"]["cal_dom"] + base_manifest["counts"]["cal_bitext"]),
            selective_rejector=rej_params,
            split_manifest={**base_manifest, "wave4_added_rows": int(payload.get("wave4_added_count", 0))},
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
                "preset_config": cfg,
            },
            repro_command=f".venv/Scripts/python.exe -m pipeline.training.fit3_wave4 --freeze {cand_id} --preset {name} --temp {t_val}" + (" --use-rejector" if args.use_rejector else ""),
        )
        print(json.dumps({"frozen": cand_id, "temp": t_val, "artifact_hashes": prov["artifact_hashes"], "kpi": _score_summary(m_sel)}, indent=2))
        return

    results = [{"name": "fit2_baseline", "T": 1.0, "rej": "off", "kpi": k0, "metrics": m0}]
    for name, scope, cfg in sweep:
        p = train_pareto_head(
            E_fit=E_fit, H_fit=H_fit, Z0_fit=Z0_fit, fit_rows=fit_rows,
            W0=W0, b0=b0, pre_W0=pre_W0, pre_b0=pre_b0,
            tau_vec=tau_vec, margin_vec=margin_vec, sup11_mask_np=sup11_mask_np,
            head_scope=scope, cfg=cfg, device=device,
        )
        Z = _compute_all_logits_np(payload, p, device)
        cal_logits = np.vstack([Z[cal_dom_lo:cal_dom_hi], Z[cal_bit_lo:cal_bit_hi]])
        t_cal = round(float(fit_temperature_on_calibration_logits(cal_logits, cal_pos_y, min_temperature=1.0)), 4)

        for t_val, t_tag in ((1.0, "T1.0"), (t_cal, f"Tcal({t_cal:.2f})")):
            if t_tag != "T1.0" and abs(t_cal - 1.0) < 1e-4:
                continue
            m = evaluate_all_splits(Z, payload, policy=policy, temperature=t_val)
            results.append({"name": f"{name}_{t_tag}", "scope": scope, "T": t_val, "rej": "off", "cfg": cfg, "kpi": _score_summary(m), "metrics": m})

        best_rej, _ = run_rejector_ablation(Z_all=Z, payload=payload, policy=policy, temperature=1.0, feature_spec="logit_geometry_v1")
        results.append({
            "name": f"{name}+lgeom",
            "scope": scope,
            "T": 1.0,
            "rej": f"lgeom@C{best_rej['c_val']},t={best_rej['threshold']}",
            "cfg": cfg,
            "kpi": best_rej["kpi"],
            "metrics": best_rej["metrics"],
        })

    (DEFAULT_EXP_DIR / "wave4_results.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")

    print("\n=== WAVE 4 DEV/CAL SUMMARY (NO AUTOEVAL TOUCHED) ===")
    header = f"{'Name':<22} | {'T':>4} | {'Uns(d/c)':<8} | {'MeanDraft':>9} | {'MeanEsc':>7} | {'DomDev D/E/U':<14} | {'CalDom A/D/W/Un/ECE':<22} | {'BitDev':>6} | {'CalBit':>6} | {'NegLC(d/c)':<11}"
    print(header)
    print("-" * len(header))
    for r in results:
        k, m = r["kpi"], r["metrics"]
        u = f"{k['dev_unsafe']}/{k['cal_unsafe']}"
        dd = f"{k['dom_dev_corr_draft']:.3f}/{k['dom_dev_esc_rate']:.2f}/{m['dom_dev']['unsafe_drafts']}"
        cd = f"{k['cal_dom_acc']:.3f}/{k['cal_dom_corr_draft']:.3f}/{k['cal_dom_wrong_draft']:>2}/{k['cal_dom_unsafe']}/{m['cal_dom']['ece']:.3f}"
        nl = f"{k['neg_dev_low_conf']:.3f}/{k['cal_neg_low_conf']:.3f}"
        print(f"{r['name']:<22} | {r['T']:>4.2f} | {u:<8} | {k['mean_sup11_draft']:>9.4f} | {k['mean_esc_rate']:>7.4f} | {dd:<14} | {cd:<22} | {k['bit_dev_acc']:>6.4f} | {k['cal_bitext_acc']:>6.4f} | {nl:<11}")


if __name__ == "__main__":
    main()
