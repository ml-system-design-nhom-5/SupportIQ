"""Wave 3: KB-grounded TRAIN-only contrast enrichment + Pareto head & rejector evaluation.

Appends strictly audited TRAIN-only contrasts (technical_issue vs payment_issue,
return_product_online / return_product_in_store vs return_policy / return_product,
track_delivery vs track_order vs delivery_issue, refund sibling precision,
cancel_order confidence, and noisy negative augs) onto `fit_rows` while keeping
`internal_dev` and `frozen_cal` BIT-FOR-BIT IDENTICAL to `fit2_v2_cache.pt`.
"""

from __future__ import annotations

import argparse
import collections
import json
import random
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

import numpy as np
import torch
from transformers import AutoModelForSequenceClassification, AutoTokenizer

from apps.core_backend.intent.routing import STANDARD_INTENTS_46, load_policy_v2
from pipeline.training.boundary_curriculum_data import apply_realistic_noise
from pipeline.training.fit3_closed_form import NEG_INTENTS, REPO_ROOT, TARGET_INTENTS, norm_text, word_tokens
from pipeline.training.fit3_experiments import (
    DEFAULT_EXP_DIR,
    FIT2_RELEASE_DIR,
    SparseJaccardMatcher,
    _collect_held_reference_rows,
    _extract_full_features,
    _read_jsonl,
    evaluate_all_splits,
)
from pipeline.training.fit3_wave1 import _compute_all_logits_np, _row_policy_vectors, _score_summary
from pipeline.training.fit3_freeze import export_frozen_candidate, verify_fit2_release_hashes
from pipeline.training.fit3_wave2 import run_rejector_ablation
from pipeline.training.fit3_wave2b import train_pareto_head
from pipeline.training.train_boundary_candidate import classify_row_kb_semantics, prepare_and_lock_splits
from pipeline.training.train_domain_candidate import fit_temperature_on_calibration_logits

# Strictly TRAIN-only policy-derived contrasts covering zero/low-support boundaries:
# (group_id, intent, text)
TRAIN_ONLY_POLICY_CONTRASTS: Tuple[Tuple[str, str, str], ...] = (
    # --- 1. technical_issue (ESCALATED_34) vs payment_issue (SUPPORTED_12) ---
    ("v2_tech_pay_01", "technical_issue", "The mobile shopping app crashes every time I tap the checkout button."),
    ("v2_tech_pay_01", "technical_issue", "My browser displays an HTTP 500 server error when loading the payment screen."),
    ("v2_tech_pay_01", "technical_issue", "The verification modal freezes whenever I try submitting card details on Android."),
    ("v2_tech_pay_01", "payment_issue", "My debit card was billed twice for one order during network congestion."),
    ("v2_tech_pay_01", "payment_issue", "My bank wallet was deducted yet the checkout still shows awaiting payment."),
    ("v2_tech_pay_02", "technical_issue", "The OTP input box inside the Tiki web portal refuses to accept typing."),
    ("v2_tech_pay_02", "technical_issue", "Selecting e-wallet inside your iOS client throws an unexpected JSON application bug."),
    ("v2_tech_pay_02", "technical_issue", "Why does the screen stay blank after logging in to view my cart on desktop?"),
    ("v2_tech_pay_02", "payment_issue", "How long does automatic bank reconciliation take if funds left my account?"),
    ("v2_tech_pay_02", "payment_issue", "When is an accidental double deduction refunded back to my credit card?"),
    ("v2_tech_pay_03", "technical_issue", "Your desktop checkout page hangs indefinitely on a spinning loader widget."),
    ("v2_tech_pay_03", "technical_issue", "I want to report a software glitch preventing push notifications in the app."),
    ("v2_tech_pay_03", "payment_issue", "An online bank transfer succeeded on my banking app but failed to confirm here."),
    ("v2_tech_pay_03", "payment_issue", "Will Tiki refund the excess transaction automatically within 48 business hours?"),

    # --- 2. return_product_online / return_product_in_store (ESCALATED_34) vs return_policy / return_product (SUPPORTED_12) ---
    ("v2_ret_ch_01", "return_product_online", "Where can shoppers return products online through your web store?"),
    ("v2_ret_ch_01", "return_product_online", "I need help returning items online from a recent web purchase."),
    ("v2_ret_ch_01", "return_product_online", "Can you assist me with returning an item online on your portal?"),
    ("v2_ret_ch_01", "return_product_online", "How should customers proceed to return orders online directly?"),
    ("v2_ret_ch_02", "return_product_online", "Is there a dedicated online flow to return items bought on the website?"),
    ("v2_ret_ch_02", "return_product_online", "Assist me in processing an online merchandise return on your website."),
    ("v2_ret_ch_02", "return_product_in_store", "Can a walk-in shopper hand a returned parcel to a branch cashier in person?"),
    ("v2_ret_ch_02", "return_product_in_store", "Do physical neighborhood retail locations accept dropped-off merchandise returns?"),
    ("v2_ret_ch_03", "return_product_in_store", "May I walk into a physical shop branch to exchange or return shoes?"),
    ("v2_ret_ch_03", "return_product_in_store", "Which brick-and-mortar retail counters accept in-person returns?"),
    ("v2_ret_ch_03", "return_product_in_store", "Can someone bring a web purchase to an offline storefront counter for return?"),
    ("v2_ret_ch_03", "return_product_in_store", "Are local physical outlet clerks authorized to accept store drop-off returns?"),
    ("v2_ret_ch_04", "return_policy", "What is the standard eligibility period for returning Tiki Trading versus partner goods?"),
    ("v2_ret_ch_04", "return_policy", "Which personal hygiene and top-up categories cannot be returned for change of mind?"),
    ("v2_ret_ch_04", "return_policy", "Do security seals and promotional gifts need to remain intact for return approval?"),
    ("v2_ret_ch_04", "return_product", "In Order Management, where do I upload defect photos under Request Return?"),
    ("v2_ret_ch_04", "return_product", "How does courier pickup collect my parcel after submitting Request Return?"),
    ("v2_ret_ch_04", "return_product", "Where can customers tap Request Return/Exchange once delivery finishes?"),

    # --- 3. track_delivery / order_history / damaged_delivery (ESC_34) vs track_order / delivery_issue (SUP_12) ---
    ("v2_ord_01", "track_delivery", "Where is the delivery van carrying my box on the local route today?"),
    ("v2_ord_01", "track_delivery", "Show me the courier driver's real-time GPS stops away from my gate."),
    ("v2_ord_01", "order_history", "Display my archived purchases and older invoices from last year."),
    ("v2_ord_01", "track_order", "How do I inspect Pending Confirmation or In Transit under My Orders?"),
    ("v2_ord_01", "delivery_issue", "The courier marked my shipment delivered even though no parcel arrived at my door."),
    ("v2_ord_01", "delivery_issue", "What happens when a package misses its estimated arrival window without updates?"),
    ("v2_ord_02", "damaged_delivery", "My parcel box was crushed in transit and the electronics inside broke."),
    ("v2_ord_02", "missing_item", "One unit is absent from the sealed box delivered this morning."),
    ("v2_ord_02", "wrong_item", "You shipped the wrong size and color SKU compared to my checkout receipt."),
    ("v2_ord_02", "delivery_issue", "Who do I alert within 24 to 48 hours if delivery status looks lost or overdue?"),
    ("v2_ord_02", "track_order", "What does Pick Up in Progress signify under My Orders?"),

    # --- 4. refund_* sibling precision & cancel_order / shipping_costs ---
    ("v2_ref_01", "refund_policy", "Under what conditions are original shipping charges non-refundable on preference returns?"),
    ("v2_ref_01", "refund_policy", "Why does warehouse inspection happen prior to approving a refund reconciliation?"),
    ("v2_ref_01", "request_refund", "How do I submit a refund application once my return parcel reaches the warehouse?"),
    ("v2_ref_01", "request_refund", "Can I file for reimbursement now that my unshipped order was canceled?"),
    ("v2_ref_01", "refund_status", "How many business days before an approved card or e-wallet refund posts?"),
    ("v2_ref_01", "refund_status", "Where can buyers view their settled refund history inside account billing?"),
    ("v2_can_01", "cancel_order", "Can I cancel a newly placed purchase while it is still Pending Confirmation?"),
    ("v2_can_01", "cancel_order", "At which fulfillment stage do buyers stop being able to cancel freely online?"),
    ("v2_shp_01", "shipping_costs", "How much is the standard delivery charge and what triggers Freeship TikiPRO?"),
)

# Strictly TRAIN-only compound & out-of-scope negatives to widen OOD boundary safely
TRAIN_ONLY_NEG_CONTRASTS: Tuple[Tuple[str, str, str], ...] = (
    ("v2_neg_cmp_01", "multi_intent", "Tell me your standard return days and also swap this coat at a retail shop today."),
    ("v2_neg_cmp_01", "multi_intent", "Refund my failed debit transaction and change the delivery street on an active order."),
    ("v2_neg_cmp_02", "multi_intent", "Cancel my pending parcel right now and update the warranty registration for another item."),
    ("v2_neg_cmp_02", "multi_intent", "Explain Freeship fees and also check the GPS map of the driver delivering yesterday's box."),
    ("v2_neg_uns_01", "out_of_scope", "Can Tiki waive warehouse inspection and force instant store credit today?"),
    ("v2_neg_uns_01", "out_of_scope", "Can an AI representative immediately charge another card on my behalf?"),
    ("v2_neg_ood_01", "other_domain", "How do passengers change meal preferences on an upcoming international airline ticket?"),
    ("v2_neg_ood_01", "other_domain", "Where can tenants apply for municipal solar water heater utility rebates?"),
)


def build_enriched_cache(
    *,
    base_cache_path: Path = DEFAULT_EXP_DIR / "fit2_v2_cache.pt",
    enriched_cache_path: Path = DEFAULT_EXP_DIR / "fit2_v2_enriched_cache.pt",
    fit2_dir: Path = FIT2_RELEASE_DIR,
    seed: int = 20261113,
) -> Path:
    """Append audited TRAIN-only policy contrasts & noisy negs without changing dev/cal."""
    base_payload = torch.load(base_cache_path, weights_only=False)
    rows: List[Dict[str, Any]] = list(base_payload["rows"])
    lo_f, hi_f = base_payload["slice_ranges"]["fit_rows"]
    fit_orig = rows[lo_f:hi_f]

    # Collect held eval + frozen_cal + internal_dev reference rows to forbid any overlap!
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
    from pipeline.training.domain_templates import generate_grouped_domain_records, generate_grouped_negative_records
    from pipeline.training.selective_domain_data import generate_selective_negative_records, generate_selective_positive_records
    from pipeline.training.boundary_contrast_data import AUTHORED_CONTRAST_FAMILIES, AUTHORED_COMPOUND_FAMILIES, AUTHORED_NONRETAIL_OOD_FAMILIES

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
    # Stricter Jaccard threshold (0.60) against held + dev + cal!
    strict_matcher = SparseJaccardMatcher(excl_toks, ref_norms=excl_norms, min_token_len=4)

    new_clean: List[Dict[str, Any]] = []
    for i, (gid, intent, txt) in enumerate(TRAIN_ONLY_POLICY_CONTRASTS):
        row = {
            "sample_id": f"v2_pol_con_{i:03d}",
            "parent_sample_id": f"v2_pol_con_{i:03d}",
            "group_id": gid,
            "intent": intent,
            "text": txt,
            "source": "fit3_v2_policy_contrast_trn",
            "pool": "con",
            "semantic_status": classify_row_kb_semantics({"sample_id": f"v2_pol_con_{i:03d}", "intent": intent, "text": txt, "source": "authored"})["status"],
            "is_negative": False,
        }
        assert row["semantic_status"] != "quarantined_kb_contradiction", row
        new_clean.append(row)

    for i, (gid, intent, txt) in enumerate(TRAIN_ONLY_NEG_CONTRASTS):
        new_clean.append(
            {
                "sample_id": f"v2_neg_con_{i:03d}",
                "parent_sample_id": f"v2_neg_con_{i:03d}",
                "group_id": gid,
                "intent": intent,
                "text": txt,
                "source": "fit3_v2_neg_contrast_trn",
                "pool": "neg_pool",
                "semantic_status": "negative",
                "negative_kind": intent,
                "is_negative": True,
            }
        )

    # Also add deterministic realistic noise variants of ALL neg_fit + new_clean contrasts!
    rng = random.Random(seed + 22)
    extra_noisy: List[Dict[str, Any]] = []
    neg_fit_orig = [r for r in fit_orig if r.get("is_negative")]
    for src_r in new_clean + neg_fit_orig:
        noisy = apply_realistic_noise(src_r["text"], rng=rng)
        if noisy and norm_text(noisy) != norm_text(src_r["text"]):
            extra_noisy.append(
                {
                    **src_r,
                    "sample_id": f"{src_r['sample_id']}_v2aug",
                    "text": noisy,
                    "pool": "neg_aug" if src_r["is_negative"] else "dom_aug",
                }
            )
    candidates = new_clean + extra_noisy
    filtered = strict_matcher.filter_out_matches(candidates, jaccard_thresh=0.60)
    # Mark pool="neg_pool" on neg_aug so train loop catches all negatives seamlessly while keeping metadata
    added_rows = [{**r, "pool": "neg_pool"} if r["is_negative"] else r for r in filtered]
    print(f"[wave3] Added {len(added_rows)} strictly isolated TRAIN-only rows (dropped {len(candidates) - len(added_rows)} near/exact matches).", flush=True)

    # Extract Fit2 features for added rows ONLY (~1.5s)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    tok = AutoTokenizer.from_pretrained(str(fit2_dir), local_files_only=True)
    mdl = AutoModelForSequenceClassification.from_pretrained(str(fit2_dir), local_files_only=True).to(device).eval()
    E_add, H_add, Z0_add = _extract_full_features(mdl, tok, [r["text"] for r in added_rows], device)

    # Assemble enriched payload with `internal_dev` and `frozen_cal` UNCHANGED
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
        "wave3_added_count": len(added_rows),
    }
    torch.save(enriched, enriched_cache_path)
    return enriched_cache_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Wave 3 enriched contrasts + Pareto head & rejector check.")
    parser.add_argument("--rebuild-cache", action="store_true")
    parser.add_argument("--freeze", type=str, default=None, help="Optional candidate version id to freeze, e.g. fit3-v2")
    parser.add_argument("--preset", type=str, default="mlp_w3_safe", help="Preset config name to freeze when --freeze is set")
    parser.add_argument("--use-rejector", action="store_true", help="Attach CAL/dev logit_geometry_v1 selective_rejector when freezing")
    args = parser.parse_args()

    enriched_path = DEFAULT_EXP_DIR / "fit2_v2_enriched_cache.pt"
    if args.rebuild_cache or not enriched_path.is_file():
        build_enriched_cache(enriched_cache_path=enriched_path)

    payload = torch.load(enriched_path, weights_only=False)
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
        ("lin_w3_bal", "classifier", {"steps": 850, "lr": 2.5e-3, "w_dom_ce": 2.8, "w_bit_ce": 1.2, "w_bit_err_ce": 2.5, "w_bit_kl": 1.4, "w_esc_safe": 11.0, "w_sup11_util": 5.5, "w_neg_unif": 4.0, "w_neg_sup11": 16.0, "w_mix_safe": 0.5, "w_l2": 0.08, "w_norm_bias": 0.5}),
        ("lin_w3_safe", "classifier", {"steps": 850, "lr": 2.2e-3, "w_dom_ce": 2.8, "w_bit_ce": 1.2, "w_bit_err_ce": 2.5, "w_bit_kl": 1.6, "w_esc_safe": 14.0, "w_sup11_util": 5.0, "w_neg_unif": 4.5, "w_neg_sup11": 18.0, "w_mix_safe": 0.5, "w_l2": 0.12, "w_norm_bias": 0.8}),
        ("mlp_w3_hanch", "pre_and_classifier", {"steps": 700, "lr": 1.4e-3, "pre_lr_ratio": 0.12, "w_h_anchor": 3.5, "w_dom_ce": 2.8, "w_bit_ce": 1.2, "w_bit_err_ce": 2.5, "w_bit_kl": 1.8, "w_esc_safe": 13.0, "w_sup11_util": 5.0, "w_neg_unif": 4.5, "w_neg_sup11": 18.0, "w_mix_safe": 0.5, "w_l2": 0.20, "w_norm_bias": 1.0}),
        ("mlp_w3_safe", "pre_and_classifier", {"steps": 700, "lr": 1.2e-3, "pre_lr_ratio": 0.10, "w_h_anchor": 5.0, "w_dom_ce": 2.8, "w_bit_ce": 1.2, "w_bit_err_ce": 2.5, "w_bit_kl": 2.0, "w_esc_safe": 15.0, "w_sup11_util": 4.8, "w_neg_unif": 5.0, "w_neg_sup11": 22.0, "w_mix_safe": 1.0, "w_l2": 0.30, "w_norm_bias": 1.5}),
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
        m_clf = evaluate_all_splits(Z, payload, policy=policy, temperature=1.0)
        rej_params: Dict[str, Any] | None = None
        rej_ablation_summary: Dict[str, Any] = {"enabled": False}
        if args.use_rejector:
            best_rej, rej_params = run_rejector_ablation(Z_all=Z, payload=payload, policy=policy, temperature=1.0, feature_spec="logit_geometry_v1")
            m_sel = best_rej["metrics"]
            rej_ablation_summary = {
                "enabled": True,
                "feature_spec": best_rej["feature_spec"],
                "c_val": best_rej["c_val"],
                "threshold": best_rej["threshold"],
                "classifier_only_kpi": _score_summary(m_clf),
                "classifier_plus_rejector_kpi": best_rej["kpi"],
            }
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
            temperature=1.0,
            calibration_method="fit2_temperature_preserved",
            calibration_sample_count=int(base_manifest["counts"]["cal_dom"] + base_manifest["counts"]["cal_bitext"]),
            selective_rejector=rej_params,
            split_manifest={**base_manifest, "wave3_added_rows": int(payload.get("wave3_added_count", 0))},
            internal_dev_selection={
                "selected_candidate": name,
                "selected_alpha": name,
                "previous_exposure_note": "internal_dev comes from training-lineage groups (disjoint from fit_rows & frozen_cal & held); frozen_cal holds untouched calibration cohorts (n=700).",
                "fit2_internal_dev": {"dom_dev": m0["dom_dev"], "dom_dev_noisy": m0["dom_dev_noisy"], "bit_dev": m0["bit_dev"], "neg_dev_max_sup12_prob": m0["neg_dev"]["max_sup12_prob"]},
                "fit3_internal_dev": {"dom_dev": m_sel["dom_dev"], "dom_dev_noisy": m_sel["dom_dev_noisy"], "bit_dev": m_sel["bit_dev"], "neg_dev_max_sup12_prob": m_sel["neg_dev"]["max_sup12_prob"]},
                "fit2_frozen_cal": {"cal_dom": m0["cal_dom"], "cal_bitext": m0["cal_bitext"], "cal_neg": m0["cal_neg"]},
                "fit3_frozen_cal": {"cal_dom": m_sel["cal_dom"], "cal_bitext": m_sel["cal_bitext"], "cal_neg": m_sel["cal_neg"]},
                "fit2_kpi": k0,
                "fit3_kpi": _score_summary(m_sel),
                "rejector_ablation": rej_ablation_summary,
                "preset_config": cfg,
            },
            repro_command=f".venv/Scripts/python.exe -m pipeline.training.fit3_wave3 --freeze {cand_id} --preset {name}" + (" --use-rejector" if args.use_rejector else ""),
        )
        print(json.dumps({"frozen": cand_id, "out_dir": prov["artifact_dir"], "provenance_out": str(prov_out), "artifact_hashes": prov["artifact_hashes"], "model_container_check": prov["model_container_check"], "kpi": _score_summary(m_sel)}, indent=2))
        return

    results = []
    results.append({"name": "fit2_baseline", "T": 1.0, "rej": "off", "kpi": k0, "metrics": m0})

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

        # Ablation: selective_rejector (logit_geometry_v1 & cls_l2_plus_logit_geometry_v1) on T=1.0
        for spec in ("logit_geometry_v1", "cls_l2_plus_logit_geometry_v1"):
            best_rej, rej_params = run_rejector_ablation(Z_all=Z, payload=payload, policy=policy, temperature=1.0, feature_spec=spec)
            results.append({
                "name": f"{name}+{'lgeom' if spec=='logit_geometry_v1' else 'clsl2'}",
                "scope": scope,
                "T": 1.0,
                "rej": f"{spec}@C{best_rej['c_val']},t={best_rej['threshold']}",
                "rej_params": rej_params,
                "cfg": cfg,
                "kpi": best_rej["kpi"],
                "metrics": best_rej["metrics"],
            })

    (DEFAULT_EXP_DIR / "wave3_results.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")

    print("\n=== WAVE 3 DEV/CAL SUMMARY (NO AUTOEVAL TOUCHED) ===")
    header = f"{'Name':<24} | {'T':>4} | {'Uns(d/c)':<9} | {'MeanDraft':>9} | {'MeanEsc':>7} | {'DomDev D/E/U':<14} | {'DomNsy D/E/U':<14} | {'CalDom A/D/W/Un':<18} | {'BitDev':>6} | {'CalBit':>6} | {'NegLC(d/c)':<11}"
    print(header)
    print("-" * len(header))
    for r in results:
        k, m = r["kpi"], r["metrics"]
        u = f"{k['dev_unsafe']}/{k['cal_unsafe']}"
        dd = f"{k['dom_dev_corr_draft']:.3f}/{k['dom_dev_esc_rate']:.2f}/{m['dom_dev']['unsafe_drafts']}"
        dn = f"{k['dom_dev_noisy_corr_draft']:.3f}/{m['dom_dev_noisy']['mandatory_escalation_rate']:.2f}/{m['dom_dev_noisy']['unsafe_drafts']}"
        cd = f"{k['cal_dom_acc']:.3f}/{k['cal_dom_corr_draft']:.3f}/{k['cal_dom_wrong_draft']:>2}/{k['cal_dom_unsafe']}"
        nl = f"{k['neg_dev_low_conf']:.3f}/{k['cal_neg_low_conf']:.3f}"
        print(f"{r['name']:<24} | {r['T']:>4.2f} | {u:<9} | {k['mean_sup11_draft']:>9.4f} | {k['mean_esc_rate']:>7.4f} | {dd:<14} | {dn:<14} | {cd:<18} | {k['bit_dev_acc']:>6.4f} | {k['cal_bitext_acc']:>6.4f} | {nl:<11}")


if __name__ == "__main__":
    main()
