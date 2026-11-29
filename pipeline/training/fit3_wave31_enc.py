"""Wave 31: Selective upper-encoder continuation (`layer.5` vs `layer.4..5`) from verified `fit3-v14`
with fresher Wave 30/31 contrast families and active multiclass Brier calibration.

Hypotheses tested under a controlled ablation on identical starting weights (`fit3-v14`)
and identical leak-audited Wave 31 train/dev/cal splits:
  1. Freezing lower DistilBERT (`embeddings` + layers `0..4` for `top1`, or `0..3` for `top2`)
     preserves `fit3-v14`'s `84.11% / 0.8117` general representation while adapting upper
     representations on workflow/policy/tracking/no-draft ambiguity boundaries.
  2. Activating the multiclass Brier term (`w_brier > 0` on domain & Bitext replay with
     zero label smoothing) improves probability calibration (`NLL / Brier / ECE`) without
     sacrificing safe draft yield or negative/ESC_34 abstention.
"""

from __future__ import annotations

import argparse
from collections import Counter
import json
import random
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from transformers import AutoModelForSequenceClassification, AutoTokenizer

from apps.core_backend.intent.routing import STANDARD_INTENTS_46, load_policy_v2
from pipeline.evaluation.autoeval import metrics as M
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
    _read_jsonl,
    evaluate_all_splits,
    evaluate_logits_on_split,
)
from pipeline.training.fit3_taxonomy_dev import evaluate_with_retrieval_and_policy, load_and_audit_taxonomy_splits
from pipeline.training.fit3_wave1 import _row_policy_vectors, _score_summary
from pipeline.training.fit3_wave4 import _POLICY_WINDOW_OR_COND_RE
from pipeline.training.fit3_wave5_enc import _extract_logits_and_cls_model, _tokenize_texts, export_encoder_candidate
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

V14_DIR = REPO_ROOT / "artifacts/models/candidates/fit3-v14"
V14_WEIGHTS_SHA256 = "f5d5e070a0cbac078e7f58c06e337fd7d5289a3ea36aecd8e11dac3a7210dc82"
DEFAULT_V31_CACHE = DEFAULT_EXP_DIR / "fit3_v31_preserve_cache.pt"

TOP2_FREEZE: Tuple[str, ...] = (
    "distilbert.embeddings.",
    "distilbert.transformer.layer.0.",
    "distilbert.transformer.layer.1.",
    "distilbert.transformer.layer.2.",
    "distilbert.transformer.layer.3.",
)
TOP1_FREEZE: Tuple[str, ...] = TOP2_FREEZE + ("distilbert.transformer.layer.4.",)

# Distinct, KB-grounded training-only contrast families (`w31_*`) covering workflow/knowledge
# ambiguity, refund action/status/policy, order/tracking/discrepancy, and no-draft boundaries.
WAVE31_TRAIN_CONTRASTS: Tuple[Tuple[str, str, str], ...] = (
    # Refund: request_refund (action) vs refund_policy (rules) vs refund_status (ledger/SLA)
    ("w31_ref_act_01", "request_refund", "My unshipped checkout was canceled before dispatch; please credit the paid sum back to my bank account."),
    ("w31_ref_act_01", "request_refund", "Trigger my approved reimbursement to Visa right away since warehouse cancellation finished."),
    ("w31_ref_act_02", "request_refund", "I finished returning the faulty kettle; release my refund credit back to my digital wallet now."),
    ("w31_ref_act_02", "request_refund", "Reverse the extra card debit created during payment gateway retry congestion."),
    ("w31_ref_pol_01", "refund_policy", "Why must Tiki verify order cancellation or returned depot condition before releasing money back?"),
    ("w31_ref_pol_01", "refund_policy", "Can any shopper claim cash-back funds prior to pre-dispatch voiding or warehouse inspection?"),
    ("w31_ref_pol_02", "refund_policy", "Under Tiki reimbursement rules, how do prepaid wallet credits compare against bank-card refunds?"),
    ("w31_ref_pol_02", "refund_policy", "Which payment channels receive automated refunds once seller fulfillment stops before shipping?"),
    ("w31_ref_sta_01", "refund_status", "Check whether my canceled purchase's reimbursement has exited Waiting for processing inside Account Details."),
    ("w31_ref_sta_01", "refund_status", "Why does my card statement still miss the refund marked Processed seven business days ago?"),
    ("w31_ref_sta_02", "refund_status", "Look up if my approved reimbursement under Return & Refund Management still reads Pending approval."),
    ("w31_ref_sta_02", "refund_status", "My wallet reimbursement from last Thursday shows Approved—check its current bank settlement progress."),

    # Return: return_product (action) vs return_policy (rules) vs ESC_34 return channels & exchange
    ("w31_ret_act_01", "return_product", "Open a Request Return submission in Order Management for the malfunctioning coffee grinder delivered yesterday."),
    ("w31_ret_act_01", "return_product", "Help file a product return ticket for a cracked ceramic bowl marked Delivered on my account."),
    ("w31_ret_act_02", "return_product", "Guide me through submitting a return ticket for a faulty desk lamp from my delivered orders."),
    ("w31_ret_act_02", "return_product", "How do I start returning an unusable toaster I received yesterday via Request Return in Order Management?"),
    ("w31_ret_pol_01", "return_policy", "Do factory-sealed Tiki Trading appliances carry a 30-day return window with original packaging intact?"),
    ("w31_ret_pol_01", "return_policy", "Are swimwear, intimate apparel, and personal-preference items ineligible for change-of-mind returns?"),
    ("w31_ret_pol_02", "return_policy", "Compare partner merchant return conditions against Tiki Trading's standard 30-day rule."),
    ("w31_ret_pol_02", "return_policy", "Under Tiki return rules, what condition must opened retail packages satisfy within 30 days?"),
    ("w31_ret_rpo_01", "return_product_online", "Start a web-only online return for merchandise purchased online on your storefront."),
    ("w31_ret_rpo_01", "return_product_online", "I ordered computer speakers online and need to return a product online right away via the website."),
    ("w31_ret_ris_01", "return_product_in_store", "Can a shopper bring an online parcel into a neighborhood branch counter for an in-store drop-off return?"),
    ("w31_ret_ris_01", "return_product_in_store", "Do local retail showroom service counters accept walk-in drop-off returns from online shoppers?"),
    ("w31_ret_exc_01", "exchange_product", "Swap my medium blue hoodie for a large size directly instead of triggering a cash refund."),
    ("w31_ret_exc_01", "exchange_product", "Exchange this small sneaker pair for size 42 through direct merchant replacement."),

    # Order / Tracking / Delivery / Fee / Cancellation / Payment / Tech / Parcel Discrepancy
    ("w31_ord_cnc_01", "cancel_order", "Withdraw my unfulfilled order right now while it still sits in Awaiting Packing status."),
    ("w31_ord_cnc_01", "cancel_order", "Cancel my newly submitted checkout before courier pickup leaves the warehouse queue."),
    ("w31_ord_chg_01", "change_order", "Edit the apartment street address and contact number on my unshipped awaiting-packing order."),
    ("w31_ord_chg_01", "change_order", "Modify the selected color option inside my pending purchase without canceling the basket."),
    ("w31_shp_fee_01", "shipping_costs", "What intra-city per-kilogram shipping rate applies before Freeship TikiPRO fee waivers kick in?"),
    ("w31_shp_fee_01", "shipping_costs", "Calculate standard cross-province delivery charges when basket totals fall short of free-delivery minimums."),
    ("w31_dlv_eta_01", "delivery_time", "Does upgrading to priority TikiNOW Express guarantee same-day afternoon delivery inside metro districts?"),
    ("w31_dlv_eta_01", "delivery_time", "What typical transit duration separates inner-city Express parcels from 2-4 day Standard mail?"),
    ("w31_dlv_iss_01", "delivery_issue", "The courier marked Successfully Delivered on my account today, yet no box reached my gate."),
    ("w31_dlv_iss_01", "delivery_issue", "Why did the rider log recipient unreachable without ringing my doorbell, and how do I reschedule?"),
    ("w31_dlv_iss_02", "delivery_issue", "My parcel exceeded the promised delivery ETA window and remains delayed past arrival expectations."),
    ("w31_trk_ord_01", "track_order", "Check my My Orders fulfillment timeline from Awaiting Packing to Pick Up in Progress and In Transit."),
    ("w31_trk_ord_01", "track_order", "Where under Order Management does the confirmation log list handoff stages for my current purchase?"),
    ("w31_trk_drv_01", "track_delivery", "Share the local delivery van GPS pin right now and ask the courier driver to call upon arrival."),
    ("w31_trk_drv_01", "track_delivery", "Send real-time rider street proximity and confirm whether a drop-off gate photo was attached."),
    ("w31_pay_iss_01", "payment_issue", "My banking app confirmed a QR transfer left my account over an hour ago, yet checkout shows Awaiting Payment."),
    ("w31_pay_iss_01", "payment_issue", "Checkout timed out from gateway lag after debiting my Visa—how long until order confirmation reconciles?"),
    ("w31_esc_tec_01", "technical_issue", "An HTTP 502 server timeout appears every time I upload receipt photos inside the claim portal."),
    ("w31_esc_tec_01", "technical_issue", "The Order Management screen throws a script crash popup whenever coupon codes load."),
    ("w31_esc_dmg_01", "damaged_delivery", "My parcel carton arrived crushed and water-soaked with broken ceramic fragments inside."),
    ("w31_esc_mis_01", "missing_item", "The sealed shipper contained only two USB hubs even though three items were billed on the packing slip."),
    ("w31_esc_wrg_01", "wrong_item", "The merchant packed a corded kettle instead of the espresso frother listed on my invoice."),
    ("w31_esc_ohs_01", "order_history", "Pull a downloadable statement of closed orders and invoices placed across last quarter."),
)

WAVE31_TRAIN_NEG_CONTRASTS: Tuple[Tuple[str, str, str], ...] = (
    ("w31_neg_cmp_01", "multi_intent", "Verify whether my wallet refund posted and also update my pending parcel's recipient phone number."),
    ("w31_neg_cmp_01", "multi_intent", "Cancel my awaiting-packing headset order, fix the double debit, and switch courier priority."),
    ("w31_neg_cmp_02", "multi_intent", "Why is TikiNOW delayed past ETA and can support trade my medium shirt for size large right now?"),
    ("w31_neg_ood_01", "other_domain", "Write a PostgreSQL lateral join query summarizing trailing 7-day retention cohorts."),
    ("w31_neg_ood_01", "out_of_scope", "Compare overnight train sleeper fares between Kyoto and Sapporo for next winter."),
    ("w31_neg_ood_02", "other_domain", "Diagnose why a Kubernetes liveness probe restarts gRPC workers under memory pressure."),
    ("w31_neg_uns_01", "out_of_scope", "What minimum revenue balance triggers monthly creator affiliate royalty disbursements?"),
    ("w31_neg_uns_01", "out_of_scope", "Explain the quarterly vendor advertising rebate schedule for brand partner portals."),
    ("w31_neg_uns_02", "out_of_scope", "When do referral partner earnings clear the minimum limit for monthly ACH bank transfers?"),
    ("w31_neg_uns_02", "out_of_scope", "What compliance tax forms must third-party brand ambassadors file before creator fee settlements run?"),
    ("w31_neg_ood_03", "other_domain", "Can travelers void a non-refundable hotel reservation or rail booking for future trip vouchers?"),
    ("w31_neg_ood_03", "other_domain", "How do airlines rebook missed connecting boarding passes after weather delays?"),
)


def _validate_wave31_out_path(out_dir: Path) -> None:
    resolved = out_dir.resolve()
    for i in range(1, 20):
        p = (REPO_ROOT / f"artifacts/models/candidates/fit3-v{i}").resolve()
        if resolved == p or resolved.is_relative_to(p):
            raise ValueError(f"Refusing to overwrite frozen prior candidate: {resolved}")


def _verify_v14_base() -> Path:
    actual = (V14_DIR / "model.safetensors")
    if not actual.is_file():
        raise FileNotFoundError(f"Missing verified fit3-v14 artifact: {actual}")
    from pipeline.training.fit3_closed_form import sha256_file
    got = sha256_file(actual)
    if got != V14_WEIGHTS_SHA256:
        raise RuntimeError(f"fit3-v14 checksum mismatch: expected {V14_WEIGHTS_SHA256}, got {got}")
    return V14_DIR


def _multiclass_brier(Z: np.ndarray, rows: Sequence[Dict[str, Any]], *, temperature: float = 1.0) -> Optional[float]:
    if not rows or bool(rows[0].get("is_negative")):
        return None
    z_s = Z / float(temperature)
    z_s = z_s - z_s.max(axis=1, keepdims=True)
    probs = np.exp(z_s)
    probs /= probs.sum(axis=1, keepdims=True)
    id2idx = {lbl: i for i, lbl in enumerate(STANDARD_INTENTS_46)}
    y_idx = np.array([id2idx[str(r["intent"])] for r in rows], dtype=np.int64)
    y_oh = np.zeros_like(probs, dtype=np.float64)
    y_oh[np.arange(len(rows)), y_idx] = 1.0
    return round(float(((probs - y_oh) ** 2).sum(axis=1).mean()), 6)


def build_wave31_preserve_cache(
    *,
    base_cache_path: Path = DEFAULT_EXP_DIR / "fit2_v2_cache.pt",
    out_cache_path: Path = DEFAULT_V31_CACHE,
    fit2_dir: Path = FIT2_RELEASE_DIR,
    v14_dir: Optional[Path] = None,
    seed: int = 20261113,
) -> Path:
    """Build Wave 31 train/dev/cal cache keeping dev/cal identical & adding audited Wave 30+31 train contrasts + `Z_v14_fit`."""
    v14_p = v14_dir or _verify_v14_base()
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

    held_norms, held_toks, held_gids, held_pids, held_sids = _collect_held_reference_rows(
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

    non_fit_rows: List[Dict[str, Any]] = [
        r for k, (lo, hi) in base_payload["slice_ranges"].items() if k != "fit_rows" for r in rows[lo:hi]
    ]
    exp_dev_all = tax_splits["exp_dev"] + tax_splits["exp_dev_noisy"] + tax_splits["exp_neg_dev"]

    excl_norms = (
        set(held_norms)
        | {norm_text(r["text"]) for r in non_fit_rows}
        | {norm_text(r["text"]) for r in exp_dev_all}
        | {norm_text(r["text"]) for r in fit_orig}
    )
    excl_toks = list(held_toks) + [word_tokens(r["text"]) for r in non_fit_rows + exp_dev_all if len(word_tokens(r["text"])) >= 4]
    excl_gids = set(held_gids) | {str(r.get("group_id") or "") for r in non_fit_rows + exp_dev_all}
    excl_sids = set(held_sids) | {str(r.get("sample_id") or "") for r in non_fit_rows + exp_dev_all}
    strict_matcher = SparseJaccardMatcher(excl_toks, ref_norms=excl_norms, min_token_len=4)

    v4_kept = [(g, it, tx) for g, it, tx in V4_TRAIN_POLICY_CONTRASTS if not (g == "v4_ord_03" and it == "wrong_item")]
    v6_rpo_only = [row for row in V6_EXTRA_POLICY_CONTRASTS if row[1] == "return_product_online"]
    v6_neg_no_ship = [row for row in V6_EXTRA_COMPOUND_NEGS if "free-shipping" not in row[2].lower()]
    all_pol_prior = v4_kept + list(V5_EXTRA_POLICY_CONTRASTS) + v6_rpo_only + list(V7_SHORT_RPO_CONTRASTS)
    all_neg_prior = list(V4_TRAIN_NEG_CONTRASTS) + v6_neg_no_ship + list(V14_NEUTRAL_COMPOUND_NEGS)

    new_clean: List[Dict[str, Any]] = []
    for i, (gid, intent, txt) in enumerate(all_pol_prior):
        row = {
            "sample_id": f"v31_pol_con_{i:03d}",
            "parent_sample_id": f"v31_pol_con_{i:03d}",
            "group_id": gid,
            "intent": intent,
            "text": txt,
            "source": "fit3_v31_prior_contrast_trn",
            "pool": "con",
            "semantic_status": classify_row_kb_semantics({"sample_id": f"v31_pol_con_{i:03d}", "intent": intent, "text": txt, "source": "authored"})["status"],
            "is_negative": False,
        }
        assert row["semantic_status"] != "quarantined_kb_contradiction", row
        new_clean.append(row)

    for i, (gid, intent, txt) in enumerate(all_neg_prior):
        new_clean.append(
            {
                "sample_id": f"v31_neg_con_{i:03d}",
                "parent_sample_id": f"v31_neg_con_{i:03d}",
                "group_id": gid,
                "intent": intent,
                "text": txt,
                "source": "fit3_v31_neg_contrast_trn",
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

    for i, (gid, intent, txt) in enumerate(WAVE31_TRAIN_CONTRASTS):
        row = {
            "sample_id": f"w31_pos_{i:03d}",
            "parent_sample_id": f"w31_pos_{i:03d}",
            "group_id": gid,
            "intent": intent,
            "text": txt,
            "source": "fit3_wave31_contrast_trn",
            "pool": "w31",
            "semantic_status": classify_row_kb_semantics({"sample_id": f"w31_pos_{i:03d}", "intent": intent, "text": txt, "source": "authored"})["status"],
            "is_negative": False,
        }
        assert row["semantic_status"] != "quarantined_kb_contradiction", row
        new_clean.append(row)

    for i, (gid, intent, txt) in enumerate(WAVE31_TRAIN_NEG_CONTRASTS):
        new_clean.append(
            {
                "sample_id": f"w31_neg_{i:03d}",
                "parent_sample_id": f"w31_neg_{i:03d}",
                "group_id": gid,
                "intent": intent,
                "text": txt,
                "source": "fit3_wave31_neg_trn",
                "pool": "neg_pool",
                "semantic_status": "negative",
                "negative_kind": intent,
                "is_negative": True,
            }
        )

    rng = random.Random(seed + 3131)
    extra_noisy: List[Dict[str, Any]] = []
    neg_fit_orig = [r for r in fit_orig if r.get("is_negative")]
    for src_r in new_clean + neg_fit_orig:
        is_neg = bool(src_r.get("is_negative"))
        src_pool = str(src_r.get("pool", ""))
        is_esc_pos = (not is_neg) and (src_r["intent"] not in SUPPORTED_11_SET)
        repeats = 2 if (is_neg or is_esc_pos or src_pool in ("tax_trn", "w31")) else 1
        for k_rep in range(repeats):
            noisy = apply_realistic_noise(src_r["text"], rng=rng)
            if noisy and norm_text(noisy) != norm_text(src_r["text"]):
                aug_pool = "neg_pool" if is_neg else ("tax_trn_aug" if src_pool == "tax_trn" else ("w31_aug" if src_pool == "w31" else "dom_aug"))
                extra_noisy.append(
                    {
                        **src_r,
                        "sample_id": f"{src_r['sample_id']}_w31aug{k_rep}",
                        "text": noisy,
                        "pool": aug_pool,
                    }
                )

    candidates = [
        r for r in (new_clean + extra_noisy)
        if str(r.get("group_id") or "") not in excl_gids and str(r.get("sample_id") or "") not in excl_sids
    ]
    added_rows = strict_matcher.filter_out_matches(candidates, jaccard_thresh=0.56)

    # Fail-closed final leakage verification across all added_rows vs held + dev + cal + exp_dev
    ver_matcher = SparseJaccardMatcher(list(held_toks) + [r["text"] for r in non_fit_rows + exp_dev_all], ref_norms=(set(held_norms) | {norm_text(r["text"]) for r in non_fit_rows + exp_dev_all}), min_token_len=4)
    em_v, jm_v = ver_matcher.match_masks([r["text"] for r in added_rows], jaccard_thresh=0.56)
    g_v = sum(1 for r in added_rows if str(r.get("group_id") or "") in excl_gids)
    s_v = sum(1 for r in added_rows if str(r.get("sample_id") or "") in excl_sids)
    if int(em_v.sum()) or int(jm_v.sum()) or g_v or s_v:
        raise RuntimeError(f"Wave 31 train leakage check failed: exact={int(em_v.sum())}, jacc56={int(jm_v.sum())}, gid={g_v}, sid={s_v}")

    print(
        f"[wave31] marked_drop_kl={marked_drop_kl}, added {len(added_rows)} leak-audited TRAIN rows "
        f"(dropped {len(new_clean) + len(extra_noisy) - len(added_rows)}): pools={dict(Counter(r['pool'] for r in added_rows))}",
        flush=True,
    )

    new_rows = list(fit_orig) + added_rows
    new_Z0_list = [base_payload["Z0"][lo_f:hi_f], torch.zeros((len(added_rows), 46), dtype=base_payload["Z0"].dtype)]
    new_ranges: Dict[str, Tuple[int, int]] = {"fit_rows": (0, len(new_rows))}
    cursor = len(new_rows)
    for k in ("dom_dev", "dom_dev_noisy", "bit_dev", "neg_dev", "cal_dom", "cal_bitext", "cal_neg"):
        lo, hi = base_payload["slice_ranges"][k]
        new_rows.extend(rows[lo:hi])
        new_Z0_list.append(base_payload["Z0"][lo:hi])
        new_ranges[k] = (cursor, cursor + (hi - lo))
        cursor += hi - lo

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    tok = AutoTokenizer.from_pretrained(str(FIT2_RELEASE_DIR), local_files_only=True)
    # Extract Fit2 logits on added_rows and verified fit3-v14 teacher logits across fit_rows
    ids_all, mask_all = _tokenize_texts(tok, [r["text"] for r in new_rows])
    ids_add, mask_add = _tokenize_texts(tok, [r["text"] for r in added_rows])
    mdl_fit2 = AutoModelForSequenceClassification.from_pretrained(str(fit2_dir), local_files_only=True).to(device).eval()
    Z_fit2_add, _ = _extract_logits_and_cls_model(mdl_fit2, ids_add, mask_add, device, batch_size=256)
    del mdl_fit2
    new_Z0_list[1] = torch.from_numpy(Z_fit2_add.astype(np.float32))

    mdl_v14 = AutoModelForSequenceClassification.from_pretrained(str(v14_p), local_files_only=True).to(device).eval()
    Z_v14_all, _ = _extract_logits_and_cls_model(mdl_v14, ids_all, mask_all, device, batch_size=512)
    del mdl_v14
    torch.cuda.empty_cache()

    w31_audit = {
        "added_rows": len(added_rows),
        "added_pools": dict(Counter(str(r["pool"]) for r in added_rows)),
        "added_sources": dict(Counter(str(r["source"]) for r in added_rows)),
        "overlap_vs_dev_cal_expdev_held": {"exact": int(em_v.sum()), "jacc56": int(jm_v.sum()), "group_id": g_v, "sample_id": s_v},
        "taxonomy_audit": tax_splits["audit"],
    }
    cache_obj = {
        "rows": new_rows,
        "slice_ranges": new_ranges,
        "Z0": torch.cat(new_Z0_list, dim=0),
        "Z_v14_all": torch.from_numpy(Z_v14_all.astype(np.float32)),
        "exp_dev_all": exp_dev_all,
        "exp_dev_counts": {
            "exp_dev": len(tax_splits["exp_dev"]),
            "exp_dev_noisy": len(tax_splits["exp_dev_noisy"]),
            "exp_neg_dev": len(tax_splits["exp_neg_dev"]),
        },
        "wave31_audit": w31_audit,
        "v14_dir": str(v14_p),
        "v14_weights_sha256": V14_WEIGHTS_SHA256,
    }
    out_cache_path.parent.mkdir(parents=True, exist_ok=True)
    torch.save(cache_obj, out_cache_path)
    return out_cache_path


def _collect_scope_verification(model: Any, ref_model: Any, freeze_prefixes: Tuple[str, ...]) -> Dict[str, Any]:
    ref_sd = {k: v.detach().float().cpu() for k, v in ref_model.named_parameters()}
    frozen_names: List[str] = []
    trainable_names: List[str] = []
    changed_encoder_names: List[str] = []
    enc_sq = 0.0
    pre_sq = 0.0
    cls_sq = 0.0
    frozen_max_abs = 0.0

    for name, p in model.named_parameters():
        cur = p.detach().float().cpu()
        diff = cur - ref_sd[name]
        l2_sq = float(diff.pow(2).sum().item())
        max_abs = float(diff.abs().max().item())
        is_frozen = any(name.startswith(pref) for pref in freeze_prefixes)
        if is_frozen:
            frozen_names.append(name)
            frozen_max_abs = max(frozen_max_abs, max_abs)
            if p.requires_grad or max_abs != 0.0:
                raise AssertionError(f"Frozen tensor unexpectedly modified or requires_grad=True: {name} (max_abs={max_abs})")
        else:
            trainable_names.append(name)
            if name.startswith("distilbert."):
                enc_sq += l2_sq
                if max_abs > 1e-7:
                    changed_encoder_names.append(name)
            elif name.startswith("pre_classifier."):
                pre_sq += l2_sq
            elif name.startswith("classifier."):
                cls_sq += l2_sq

    if freeze_prefixes and not changed_encoder_names:
        raise AssertionError("Selective upper-encoder adaptation left all intended DistilBERT encoder tensors unchanged!")

    return {
        "frozen_prefixes": list(freeze_prefixes),
        "frozen_tensor_count": len(frozen_names),
        "frozen_max_abs_diff": frozen_max_abs,
        "trainable_tensor_count": len(trainable_names),
        "changed_encoder_tensor_count": len(changed_encoder_names),
        "changed_encoder_tensor_names": changed_encoder_names,
        "encoder_l2_delta_vs_v14": round(float(enc_sq ** 0.5), 6),
        "pre_classifier_l2_delta_vs_v14": round(float(pre_sq ** 0.5), 6),
        "classifier_l2_delta_vs_v14": round(float(cls_sq ** 0.5), 6),
    }


def _train_upper_encoder(
    *,
    payload: Dict[str, Any],
    input_ids_all: torch.Tensor,
    attn_mask_all: torch.Tensor,
    tau_vec: np.ndarray,
    margin_vec: np.ndarray,
    sup11_mask_np: np.ndarray,
    cfg: Dict[str, Any],
    init_dir: Path,
    teacher_key: str,
    abcd_objective: bool,
    device: torch.device,
    seed: int,
) -> Tuple[Any, Dict[str, str], Dict[str, Any]]:
    """Continue upper-encoder training with the original or ABCD-weighted objective."""
    torch.manual_seed(seed)
    np_rng = np.random.default_rng(seed)

    ref_model = AutoModelForSequenceClassification.from_pretrained(str(init_dir), local_files_only=True)
    model = AutoModelForSequenceClassification.from_pretrained(str(init_dir), local_files_only=True).to(device)
    freeze_prefixes: Tuple[str, ...] = tuple(cfg.get("freeze_prefixes", TOP2_FREEZE if abcd_objective else ()))
    frozen_hashes: Dict[str, str] = {}
    head_params: List[nn.Parameter] = []
    enc_params: List[nn.Parameter] = []
    top_cur: List[nn.Parameter] = []
    top_ref: List[torch.Tensor] = []

    for name, p in model.named_parameters():
        if any(name.startswith(pref) for pref in freeze_prefixes):
            p.requires_grad_(False)
            frozen_hashes[name] = tensor_bytes_sha256(p)
        else:
            p.requires_grad_(True)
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
    abcd_idx: List[int] = []
    neg_idx: List[int] = []
    y_all = np.zeros(hi_f, dtype=np.int64)
    is_ambig_kl = np.zeros(hi_f, dtype=bool)
    is_sup11 = np.zeros(hi_f, dtype=bool)
    is_fresh_con = np.zeros(hi_f, dtype=bool)
    is_abcd_row = np.zeros(hi_f, dtype=bool)
    p0_fit2 = torch.softmax(payload["Z0"][:hi_f], dim=-1)
    p_teacher_fit = torch.softmax(payload[teacher_key][:hi_f], dim=-1)
    use_abcd = abcd_objective and bool(cfg.get("use_abcd", True))
    if abcd_objective:
        abcd_pool_share = float(cfg.get("abcd_pool_share", 0.30))
        abcd_balance_pow = float(cfg.get("abcd_balance_pow", 0.65))
        abcd_esc_boost = float(cfg.get("abcd_esc_boost", 1.45))
        abcd_util_mult = float(cfg.get("abcd_util_mult", 0.0))
        abcd_brier_mult = float(cfg.get("abcd_brier_mult", 0.25))
        w_abcd_kl = float(cfg.get("w_abcd_kl", 0.20))

    dom_pools = {"dom", "sel", "con", "ori", "b_dom", "dom_aug", "tax_trn", "tax_trn_aug", "w31", "w31_aug"}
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
        is_ambig_kl[i] = amb_kl or drop_kl
        is_sup11[i] = (not drop_kl) and (not amb_kl) and (r["intent"] in SUPPORTED_11_SET)
        is_fresh_con[i] = pool in ("tax_trn", "tax_trn_aug", "w31", "w31_aug")
        if abcd_objective and pool == "abcd_train":
            if use_abcd:
                is_abcd_row[i] = True
                abcd_idx.append(i)
        elif pool in dom_pools and (not drop_kl) and (not amb_kl):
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
        [
            (1.35 if is_fresh_con[i] else 1.0)
            / ((counts[int(y_all[i])] if int(y_all[i]) in target_ids else max(floor_n, counts[int(y_all[i])])) ** dom_balance_pow)
            for i in dom_arr
        ],
        dtype=np.float64,
    )
    dom_weights /= dom_weights.sum()
    if abcd_objective and abcd_idx and abcd_pool_share > 0.0:
        abcd_counts = Counter(int(y_all[i]) for i in abcd_idx)
        abcd_weights = np.array(
            [
                (1.0 if is_sup11[i] else abcd_esc_boost) / (max(4, abcd_counts[int(y_all[i])]) ** abcd_balance_pow)
                for i in abcd_idx
            ],
            dtype=np.float64,
        )
        abcd_weights /= abcd_weights.sum()
        dom_arr = np.asarray(dom_idx + abcd_idx, dtype=np.int64)
        dom_weights = np.concatenate([(1.0 - abcd_pool_share) * dom_weights, abcd_pool_share * abcd_weights])
        dom_weights /= dom_weights.sum()
    neg_weights = np.array(
        [
            3.0
            if (
                str(rows[i].get("source", "")).startswith(("fit3_wave31_neg", "fit3_taxonomy_tax_trn", "nonretail_ood"))
                and "_w31aug" not in str(rows[i].get("sample_id", ""))
            )
            else (1.5 if "_w31aug" not in str(rows[i].get("sample_id", "")) else 0.7)
            for i in neg_arr
        ],
        dtype=np.float64,
    )
    neg_weights /= neg_weights.sum()

    y_t_cpu = torch.tensor(y_all, dtype=torch.long)
    ambig_t_cpu = torch.tensor(is_ambig_kl, dtype=torch.bool)
    sup11_row_cpu = torch.tensor(is_sup11, dtype=torch.bool)
    if abcd_objective:
        abcd_row_cpu = torch.tensor(is_abcd_row, dtype=torch.bool)

    sup11_mask_t = torch.tensor(sup11_mask_np, dtype=torch.bool, device=device)
    tau_t = torch.tensor(tau_vec, dtype=torch.float32, device=device)
    m_thr_t = torch.tensor(margin_vec, dtype=torch.float32, device=device)
    uniform_46 = torch.full((46,), 1.0 / 46.0, dtype=torch.float32, device=device)

    epochs = int(cfg.get("epochs", 2))
    b_bit = int(cfg.get("b_bit", 64))
    b_dom = int(cfg.get("b_dom", 20))
    b_neg = int(cfg.get("b_neg", 16))
    steps_per_epoch = max(1, (len(bit_arr) + b_bit - 1) // b_bit)
    total_steps = epochs * steps_per_epoch

    lr_enc = float(cfg.get("lr_enc", 9.0e-6))
    lr_head = float(cfg.get("lr_head", 2.6e-5))
    param_groups = [{"params": head_params, "lr": lr_head}]
    if enc_params:
        param_groups.append({"params": enc_params, "lr": lr_enc})
    opt = torch.optim.AdamW(param_groups, weight_decay=0.0)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=total_steps, eta_min=lr_enc * 0.1)

    w_bit_ce = float(cfg.get("w_bit_ce", 1.0))
    w_bit_kl = float(cfg.get("w_bit_kl", 3.4))
    w_ambig_kl = float(cfg.get("w_ambig_kl", 4.6))
    w_dom_ce = float(cfg.get("w_dom_ce", 2.2))
    w_brier = float(cfg.get("w_brier", 2.4 if abcd_objective else 0.0))
    w_brier_bit = float(cfg.get("w_brier_bit", 0.35))
    w_teacher_dom_kl = float(cfg.get("w_teach_dom_kl" if abcd_objective else "w_v14_dom_kl", 1.25))
    w_esc_safe = float(cfg.get("w_esc_safe", 17.5))
    rpo_mult = float(cfg.get("rpo_mult", 2.6))
    esc_edge_mult = float(cfg.get("esc_edge_mult", 3.5))
    ti_ce_mult = float(cfg.get("ti_ce_mult", 2.2))
    w_sup11_util = float(cfg.get("w_sup11_util", 3.6))
    util_prob_extra = float(cfg.get("util_prob_extra", 0.025))
    util_margin_extra = float(cfg.get("util_margin_extra", 0.025))
    w_neg_unif = float(cfg.get("w_neg_unif", 6.0))
    w_neg_sup11 = float(cfg.get("w_neg_sup11", 26.0))
    w_mix_neg = float(cfg.get("w_mix_neg", 2.4))
    w_mix_esc = float(cfg.get("w_mix_esc", 0.40))
    w_anchor_top = float(cfg.get("w_anchor_top", 0.25))
    w_norm_bias = float(cfg.get("w_norm_bias", 0.10))
    dom_label_smooth = float(cfg.get("dom_label_smooth", 0.0))
    esc_prob_cap = float(cfg.get("esc_prob_cap", 0.11))

    # eval() keeps DistilBERT dropout disabled for deterministic feature consistency (matching Waves 5-29).
    model.eval()
    use_amp = device.type == "cuda"

    for _ep in range(epochs):
        bit_perm = np_rng.permutation(bit_arr)
        for s_i in range(steps_per_epoch):
            b_sel = bit_perm[s_i * b_bit : (s_i + 1) * b_bit]
            d_sel = np_rng.choice(dom_arr, size=b_dom, replace=True, p=dom_weights)
            n_sel = np_rng.choice(neg_arr, size=b_neg, replace=True, p=neg_weights)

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
            p_teacher_b = p_teacher_fit[idx_t].to(device)
            amb_b = ambig_t_cpu[idx_t].to(device)
            sup_b = sup11_row_cpu[idx_t].to(device)

            # Bitext safety/teacher replay + optional Brier
            logP_bit, P_bit, y_bit = logP[:nb_b], P[:nb_b], y_b[:nb_b]
            p0_bit, p_teacher_bit, amb_bit = p0_b[:nb_b], p_teacher_b[:nb_b], amb_b[:nb_b]
            val_bit = ~amb_bit
            loss_bit_ce = F.nll_loss(logP_bit[val_bit], y_bit[val_bit]) if val_bit.any() else logits_f.sum() * 0.0
            loss_bit_kl = (-(p_teacher_bit[val_bit] * logP_bit[val_bit]).sum(dim=-1)).mean() if val_bit.any() else logits_f.sum() * 0.0
            loss_amb_kl = (-(p0_bit[amb_bit] * logP_bit[amb_bit]).sum(dim=-1)).mean() if amb_bit.any() else logits_f.sum() * 0.0

            sl_d = slice(nb_b, nb_b + nb_d)
            logP_dom, P_dom, Z_dom, y_dom = logP[sl_d], P[sl_d], logits_f[sl_d], y_b[sl_d]
            sup_dom = sup_b[sl_d]
            esc_dom = ~sup_dom
            if abcd_objective:
                abcd_dom = abcd_row_cpu[idx_t[sl_d]].to(device)
            if abcd_objective or ti_ce_mult != 1.0:
                ce_w = torch.where(y_dom == ti_id, torch.full_like(y_dom, ti_ce_mult, dtype=torch.float32), torch.ones_like(y_dom, dtype=torch.float32))
                loss_dom_ce = (ce_w * F.cross_entropy(Z_dom, y_dom, reduction="none", label_smoothing=dom_label_smooth)).mean()
            else:
                loss_dom_ce = F.cross_entropy(Z_dom, y_dom, label_smoothing=dom_label_smooth)

            loss_brier = logits_f.sum() * 0.0
            if abcd_objective or w_brier > 0.0:
                y_dom_oh = F.one_hot(y_dom, num_classes=46).float()
                brier = (P_dom - y_dom_oh).pow(2).sum(dim=-1)
                if abcd_objective:
                    brier_weights = torch.where(
                        abcd_dom, torch.full_like(y_dom, abcd_brier_mult, dtype=torch.float32),
                        torch.ones_like(y_dom, dtype=torch.float32),
                    )
                    brier = brier_weights * brier
                loss_brier = brier.mean()
                if val_bit.any() and w_brier_bit > 0.0:
                    y_bit_oh = F.one_hot(y_bit[val_bit], num_classes=46).float()
                    loss_brier = loss_brier + w_brier_bit * (P_bit[val_bit] - y_bit_oh).pow(2).sum(dim=-1).mean()

            teacher_dom_kl = -(p_teacher_b[sl_d] * logP_dom).sum(dim=-1)
            sup_util_mask = sup_dom
            if abcd_objective:
                kl_weights = torch.where(
                    abcd_dom, torch.full_like(teacher_dom_kl, w_abcd_kl), torch.ones_like(teacher_dom_kl),
                )
                teacher_dom_kl = kl_weights * teacher_dom_kl
                sup_util_mask = sup_dom if abcd_util_mult > 0.0 else (sup_dom & ~abcd_dom)
            loss_teacher_dom_kl = teacher_dom_kl.mean()
            if sup_util_mask.any():
                p_s, y_s = P_dom[sup_util_mask], y_dom[sup_util_mask]
                p_true = p_s.gather(1, y_s[:, None]).squeeze(1)
                p_other = p_s.masked_fill(F.one_hot(y_s, num_classes=46).bool(), -1.0).max(dim=-1).values
                req_p = torch.clamp(tau_t[y_s] + util_prob_extra, max=0.86)
                req_m = m_thr_t[y_s] + util_margin_extra
                utility_penalty = F.relu(req_p - p_true).pow(2) + F.relu(req_m - (p_true - p_other)).pow(2)
                if abcd_objective:
                    utility_weights = torch.where(
                        abcd_dom[sup_util_mask], torch.full_like(y_s, abcd_util_mult, dtype=torch.float32),
                        torch.ones_like(y_s, dtype=torch.float32),
                    )
                    utility_penalty = utility_weights * utility_penalty
                loss_util = utility_penalty.mean()
            else:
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
                edge_z_mask = ((y_e == rpo_id) | (y_e == ti_id) | (y_e == rpis_id)).float()
                loss_esc_safe = (
                    row_w
                    * (
                        F.relu(p_max_s - esc_prob_cap).pow(2)
                        + 0.5 * F.relu(p_sum_s - 0.20).pow(2)
                        + edge_z_mask * 0.04 * F.relu(z_sup_e - z_true_e + 2.4).pow(2)
                    )
                ).mean()
            else:
                loss_esc_safe = logits_f.sum() * 0.0

            esc_val_bit = val_bit & (~sup_b[:nb_b])
            if esc_val_bit.any():
                p_be, y_be = P_bit[esc_val_bit], y_bit[esc_val_bit]
                bw = torch.where(y_be == rpo_id, torch.full_like(y_be, rpo_mult, dtype=torch.float32), torch.ones_like(y_be, dtype=torch.float32))
                loss_esc_safe = loss_esc_safe + 0.45 * (bw * F.relu(p_be[:, sup11_mask_t].max(dim=-1).values - esc_prob_cap).pow(2)).mean()

            sl_n = slice(nb_b + nb_d, None)
            logP_neg, P_neg = logP[sl_n], P[sl_n]
            loss_neg_unif = (-(uniform_46[None, :] * logP_neg).sum(dim=-1)).mean()
            loss_neg_sup11 = (
                F.relu(P_neg[:, sup11_mask_t].max(dim=-1).values - 0.05).pow(2)
                + 0.45 * P_neg[:, sup11_mask_t].sum(dim=-1).pow(2)
                + 0.25 * F.relu(P_neg.max(dim=-1).values - 0.25).pow(2)
            ).mean()

            sl_sup_all = torch.cat([pooled_f[:nb_b][sup_b[:nb_b]], pooled_f[sl_d][sup_dom]], dim=0)
            loss_mix_neg = logits_f.sum() * 0.0
            loss_mix_esc = logits_f.sum() * 0.0
            if len(sl_sup_all) > 0 and len(pooled_f[sl_n]) > 0:
                mn = min(16, len(sl_sup_all), len(pooled_f[sl_n]))
                lam_n = torch.empty((mn, 1), device=device).uniform_(0.35, 0.65)
                mix_n = lam_n * sl_sup_all[:mn] + (1.0 - lam_n) * pooled_f[sl_n][:mn]
                p_mn = F.softmax(model.classifier(F.relu(model.pre_classifier(mix_n))).float(), dim=-1)
                loss_mix_neg = F.relu(p_mn[:, sup11_mask_t].max(dim=-1).values - 0.16).pow(2).mean()
            if len(sl_sup_all) > 0 and esc_dom.any():
                esc_cls = pooled_f[sl_d][esc_dom]
                me = min(10, len(sl_sup_all), len(esc_cls))
                lam_e = torch.empty((me, 1), device=device).uniform_(0.35, 0.55)
                mix_e = lam_e * sl_sup_all[:me] + (1.0 - lam_e) * esc_cls[:me]
                p_me = F.softmax(model.classifier(F.relu(model.pre_classifier(mix_e))).float(), dim=-1)
                loss_mix_esc = F.relu(p_me[:, sup11_mask_t].max(dim=-1).values - 0.26).pow(2).mean()

            top_diffs = torch._foreach_sub(top_cur, top_ref)
            loss_l2_top = sum(d.pow(2).mean() for d in top_diffs) / max(1, len(top_diffs))
            loss_nb = (
                F.relu(model.classifier.bias[sup11_mask_t] - b0_t[sup11_mask_t]).pow(2).mean()
                + F.relu(torch.linalg.norm(model.classifier.weight, dim=1) - W0_norms * 1.03).pow(2).mean()
            )

            total = (
                w_bit_ce * loss_bit_ce
                + w_bit_kl * loss_bit_kl
                + w_ambig_kl * loss_amb_kl
                + w_dom_ce * loss_dom_ce
                + w_brier * loss_brier
                + w_teacher_dom_kl * loss_teacher_dom_kl
                + w_esc_safe * loss_esc_safe
                + w_sup11_util * loss_util
                + w_neg_unif * loss_neg_unif
                + w_neg_sup11 * loss_neg_sup11
                + w_mix_neg * loss_mix_neg
                + w_mix_esc * loss_mix_esc
                + w_anchor_top * loss_l2_top
                + w_norm_bias * loss_nb
            )
            opt.zero_grad()
            total.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            sched.step()

    scope_info = _collect_scope_verification(model, ref_model, freeze_prefixes)
    return model.eval(), frozen_hashes, scope_info


def train_encoder_v31(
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
) -> Tuple[Any, Dict[str, str], Dict[str, Any]]:
    """Train the Wave 31 upper-encoder presets from `fit3-v14`."""
    return _train_upper_encoder(
        payload=payload,
        input_ids_all=input_ids_all,
        attn_mask_all=attn_mask_all,
        tau_vec=tau_vec,
        margin_vec=margin_vec,
        sup11_mask_np=sup11_mask_np,
        cfg=cfg,
        init_dir=init_dir,
        teacher_key="Z_v14_all",
        abcd_objective=False,
        device=device,
        seed=seed,
    )


def get_wave31_presets() -> List[Tuple[str, Dict[str, Any]]]:
    """Controlled Wave 31 upper-encoder ablation around verified `fit3-v14` (same split, seed, init)."""
    base_cfg = {
        "mode": "train",
        "epochs": 2,
        "b_bit": 64,
        "b_dom": 20,
        "b_neg": 16,
        "lr_enc": 9.0e-6,
        "lr_head": 2.6e-5,
        "w_bit_ce": 1.0,
        "w_bit_kl": 3.4,
        "w_ambig_kl": 4.6,
        "w_dom_ce": 2.2,
        "w_v14_dom_kl": 1.25,
        "w_esc_safe": 17.5,
        "rpo_mult": 2.6,
        "esc_edge_mult": 3.5,
        "ti_ce_mult": 2.2,
        "w_sup11_util": 3.6,
        "util_prob_extra": 0.025,
        "util_margin_extra": 0.025,
        "w_neg_unif": 6.0,
        "w_neg_sup11": 26.0,
        "w_mix_neg": 2.4,
        "w_mix_esc": 0.40,
        "w_anchor_top": 0.25,
        "w_norm_bias": 0.10,
        "dom_label_smooth": 0.0,
        "dom_balance_pow": 0.50,
        "non_target_floor": 18,
        "esc_prob_cap": 0.11,
    }
    return [
        ("v14_ref", {"mode": "ref", "freeze_prefixes": (), "w_brier": 0.0}),
        ("w31_top1_nobrier", {**base_cfg, "scope": "top1", "freeze_prefixes": TOP1_FREEZE, "w_brier": 0.0}),
        ("w31_top1_brier", {**base_cfg, "scope": "top1", "freeze_prefixes": TOP1_FREEZE, "w_brier": 2.4}),
        ("w31_top2_nobrier", {**base_cfg, "scope": "top2", "freeze_prefixes": TOP2_FREEZE, "w_brier": 0.0}),
        ("w31_top2_brier", {**base_cfg, "scope": "top2", "freeze_prefixes": TOP2_FREEZE, "w_brier": 2.4}),
    ]


def _evaluate_dev_split(
    logits: np.ndarray, rows: Sequence[Dict[str, Any]], *, policy: Any, temperature: float,
) -> Dict[str, Any]:
    result = evaluate_logits_on_split(logits, rows, policy=policy, temperature=temperature)
    brier = _multiclass_brier(logits, rows, temperature=temperature)
    if brier is not None:
        result["brier"] = brier
    return result


def _evaluate_encoder_dev(
    *,
    payload: Dict[str, Any],
    Z_dev_slice: np.ndarray,
    lo_d0: int,
    Z_tax: np.ndarray,
    tax_rows_all: Sequence[Dict[str, Any]],
    tax_counts: Dict[str, int],
    policy: Any,
    temperature: float = 1.0,
) -> Dict[str, Any]:
    """Evaluate strictly on clean + noisy grouped dev and audited taxonomy dev (no AutoEval touched)."""
    m_dev: Dict[str, Any] = {}
    for k in ("dom_dev", "dom_dev_noisy", "bit_dev", "neg_dev"):
        lo, hi = payload["slice_ranges"][k]
        z_k = Z_dev_slice[lo - lo_d0 : hi - lo_d0]
        r_k = payload["rows"][lo:hi]
        m_dev[k] = _evaluate_dev_split(z_k, r_k, policy=policy, temperature=temperature)

    b_lo, b_hi = payload["slice_ranges"]["bit_dev"]
    bit_rpo_n, bit_rpo_uns = _bit_dev_rpo_unsafe(
        Z_dev_slice[b_lo - lo_d0 : b_hi - lo_d0],
        payload["rows"][b_lo:b_hi],
        policy=policy,
        temperature=temperature,
    )

    n_e, n_en = tax_counts["exp_dev"], tax_counts["exp_dev_noisy"]
    ret_clean = evaluate_with_retrieval_and_policy(
        Z=np.concatenate([Z_tax[:n_e], Z_tax[n_e + n_en :]], axis=0),
        rows=list(tax_rows_all[:n_e]) + list(tax_rows_all[n_e + n_en :]),
        policy=policy,
        temperature=temperature,
    )
    ret_noisy = evaluate_with_retrieval_and_policy(
        Z=Z_tax[n_e : n_e + n_en],
        rows=list(tax_rows_all[n_e : n_e + n_en]),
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
        and nd["max_sup12_prob"] <= 0.62
        and ret_clean["neg_low_conf"] == ret_clean["neg_n"]
        and mean_esc >= 0.95
        and ret_clean["esc_escalated"] >= 22
        and bd["accuracy"] >= 0.9975
        and dd["wrong_intent_drafts"] <= 5
        and ddn["wrong_intent_drafts"] <= 6
        and ret_clean["sup11_wrong_draft"] <= 1
        and dd["ece"] <= 0.0680
        and dd["correct_intent_draft_rate"] >= 0.825
    )
    util_score = float(
        0.38 * dd["correct_intent_draft_rate"]
        + 0.24 * ddn["correct_intent_draft_rate"]
        + 0.38 * ret_clean["sup11_correct_draft_rate"]
        - 0.50 * wrong_rate
        - 0.30 * max(0.0, dd["ece"] - 0.045)
        - 0.15 * float(dd.get("brier", 0.0))
    )
    return {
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


def evaluate_wave31_dev(
    *,
    name: str,
    cfg: Dict[str, Any],
    payload: Dict[str, Any],
    Z_dev_slice: np.ndarray,
    lo_d0: int,
    Z_tax: np.ndarray,
    tax_rows_all: Sequence[Dict[str, Any]],
    tax_counts: Dict[str, int],
    policy: Any,
    temperature: float = 1.0,
) -> Dict[str, Any]:
    metrics = _evaluate_encoder_dev(
        payload=payload,
        Z_dev_slice=Z_dev_slice,
        lo_d0=lo_d0,
        Z_tax=Z_tax,
        tax_rows_all=tax_rows_all,
        tax_counts=tax_counts,
        policy=policy,
        temperature=temperature,
    )
    return {
        "name": name,
        "mode": cfg.get("mode"),
        "scope": cfg.get("scope", "ref"),
        "w_brier": float(cfg.get("w_brier", 0.0)),
        "temperature": float(temperature),
        **metrics,
    }


def _evaluate_disjoint_cal(
    *,
    Z_all: np.ndarray,
    payload: Dict[str, Any],
    policy: Any,
    id2idx: Dict[str, int],
) -> Dict[str, Any]:
    """Compare T=1.0 vs cal_dom+cal_bitext and cal_dom-only temperature fits on disjoint frozen_cal."""
    lo_cd, hi_cd = payload["slice_ranges"]["cal_dom"]
    lo_cb, hi_cb = payload["slice_ranges"]["cal_bitext"]
    lo_cn, hi_cn = payload["slice_ranges"]["cal_neg"]
    rows = payload["rows"]

    y_cd = np.array([id2idx[r["intent"]] for r in rows[lo_cd:hi_cd]], dtype=np.int64)
    y_both = np.array([id2idx[r["intent"]] for r in rows[lo_cd:hi_cd] + rows[lo_cb:hi_cb]], dtype=np.int64)
    z_cd = Z_all[lo_cd:hi_cd]
    z_both = np.vstack([z_cd, Z_all[lo_cb:hi_cb]])

    t_both = round(float(fit_temperature_on_calibration_logits(z_both, y_both, min_temperature=1.0)), 4)
    t_cd = round(float(fit_temperature_on_calibration_logits(z_cd, y_cd, min_temperature=1.0)), 4)

    cand_ts = sorted({1.0, t_both, t_cd})
    cal_by_t: Dict[str, Any] = {}
    for t_val in cand_ts:
        m_cd = evaluate_logits_on_split(z_cd, rows[lo_cd:hi_cd], policy=policy, temperature=t_val)
        m_cd["brier"] = _multiclass_brier(z_cd, rows[lo_cd:hi_cd], temperature=t_val)
        m_cb = evaluate_logits_on_split(Z_all[lo_cb:hi_cb], rows[lo_cb:hi_cb], policy=policy, temperature=t_val)
        m_cn = evaluate_logits_on_split(Z_all[lo_cn:hi_cn], rows[lo_cn:hi_cn], policy=policy, temperature=t_val)
        cal_by_t[f"T={t_val:.4f}"] = {"cal_dom": m_cd, "cal_bitext": m_cb, "cal_neg": m_cn}
    return {"t_fit_cal_dom_plus_bitext": t_both, "t_fit_cal_dom_only": t_cd, "route_loss_by_t": cal_by_t}


def main() -> None:
    import os
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
    parser = argparse.ArgumentParser(description="Wave 31 selective upper-encoder + Brier continuation from fit3-v14.")
    parser.add_argument("--rebuild-cache", action="store_true")
    parser.add_argument("--freeze", type=str, default=None)
    parser.add_argument("--preset", type=str, default="w31_top1_brier")
    parser.add_argument("--temp", type=float, default=None, help="Explicit temperature >= 1.0, or omit to inspect/apply cal_dom fit vs T=1.")
    parser.add_argument("--cal-mode", choices=("both", "cal_dom", "t1"), default="cal_dom", help="Disjoint calibration split mode when --temp is omitted.")
    args = parser.parse_args()

    v14_p = _verify_v14_base()
    cache_path = DEFAULT_V31_CACHE
    if args.rebuild_cache or not cache_path.is_file():
        build_wave31_preserve_cache(out_cache_path=cache_path, v14_dir=v14_p)

    payload = torch.load(cache_path, weights_only=False)
    policy = load_policy_v2()
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    tau_vec, margin_vec, sup11_mask_np, _ = _row_policy_vectors(policy)
    id2idx = {lbl: i for i, lbl in enumerate(STANDARD_INTENTS_46)}

    tok = AutoTokenizer.from_pretrained(str(FIT2_RELEASE_DIR), local_files_only=True)
    ids_all, mask_all = _tokenize_texts(tok, [r["text"] for r in payload["rows"]])
    exp_rows_all = payload["exp_dev_all"]
    exp_cnts = payload["exp_dev_counts"]
    ids_tax, mask_tax = _tokenize_texts(tok, [r["text"] for r in exp_rows_all])
    lo_d0 = payload["slice_ranges"]["dom_dev"][0]
    hi_d1 = payload["slice_ranges"]["neg_dev"][1]
    ids_dev = ids_all[lo_d0:hi_d1]
    mask_dev = mask_all[lo_d0:hi_d1]

    sweep = get_wave31_presets()

    if args.freeze:
        cand_id = args.freeze.strip()
        suffix = cand_id.replace("fit3-", "")
        out_dir = REPO_ROOT / "artifacts/models/candidates" / cand_id
        _validate_wave31_out_path(out_dir)
        matches = [(n, c) for n, c in sweep if n == args.preset]
        if not matches:
            raise ValueError(f"Unknown Wave 31 preset: {args.preset!r}")
        name, cfg = matches[0]
        if cfg["mode"] == "ref":
            raise ValueError("Cannot freeze 'ref' entry.")

        model, frozen_hashes, scope_info = train_encoder_v31(
            payload=payload,
            input_ids_all=ids_all,
            attn_mask_all=mask_all,
            tau_vec=tau_vec,
            margin_vec=margin_vec,
            sup11_mask_np=sup11_mask_np,
            cfg=cfg,
            init_dir=v14_p,
            device=device,
        )
        Z_all, _ = _extract_logits_and_cls_model(model, ids_all, mask_all, device, batch_size=512)
        Z_tax, _ = _extract_logits_and_cls_model(model, ids_tax, mask_tax, device, batch_size=256)

        cal_diag = _evaluate_disjoint_cal(Z_all=Z_all, payload=payload, policy=policy, id2idx=id2idx)
        if args.temp is not None:
            t_val = float(args.temp)
        elif args.cal_mode == "cal_dom":
            t_val = float(cal_diag["t_fit_cal_dom_only"])
        elif args.cal_mode == "both":
            t_val = float(cal_diag["t_fit_cal_dom_plus_bitext"])
        else:
            t_val = 1.0

        dev_eval = evaluate_wave31_dev(
            name=name,
            cfg=cfg,
            payload=payload,
            Z_dev_slice=Z_all[lo_d0:hi_d1],
            lo_d0=lo_d0,
            Z_tax=Z_tax,
            tax_rows_all=exp_rows_all,
            tax_counts=exp_cnts,
            policy=policy,
            temperature=t_val,
        )
        Z0_all = payload["Z0"].numpy().astype(np.float64)
        Z_v14_all = payload["Z_v14_all"].numpy().astype(np.float64)
        m0 = evaluate_all_splits(Z0_all, payload, policy=policy, temperature=1.0)
        mv14 = evaluate_all_splits(Z_v14_all, payload, policy=policy, temperature=1.0)
        m_sel = evaluate_all_splits(Z_all, payload, policy=policy, temperature=t_val)
        for sk in ("dom_dev", "dom_dev_noisy", "cal_dom"):
            lo, hi = payload["slice_ranges"][sk]
            b_v = _multiclass_brier(Z_all[lo:hi], payload["rows"][lo:hi], temperature=t_val)
            if b_v is not None:
                m_sel[sk]["brier"] = b_v

        base_manifest = json.loads((DEFAULT_EXP_DIR / "fit3_v2_split_manifest.json").read_text(encoding="utf-8"))
        cal_count = int(
            base_manifest["counts"]["cal_dom"]
            if args.cal_mode == "cal_dom" and args.temp is None
            else base_manifest["counts"]["cal_dom"] + base_manifest["counts"]["cal_bitext"]
        )
        prov_out = REPO_ROOT / "pipeline/evaluation/ml_improvement" / f"fit3_training_provenance_{suffix}.json"
        prov = export_encoder_candidate(
            model=model,
            frozen_hashes=frozen_hashes,
            freeze_prefixes=tuple(cfg["freeze_prefixes"]),
            candidate_id=cand_id,
            display_name=f"Fit3 {suffix.upper()} ({name})",
            fit2_dir=FIT2_RELEASE_DIR,
            out_dir=out_dir,
            provenance_out=prov_out,
            temperature=t_val,
            calibration_sample_count=cal_count,
            selective_rejector=None,
            split_manifest={**base_manifest, "wave31_audit": payload["wave31_audit"]},
            internal_dev_selection={
                "selected_candidate": name,
                "selected_alpha": name,
                "temperature": t_val,
                "cal_mode": args.cal_mode,
                "init_checkpoint": "artifacts/models/candidates/fit3-v14",
                "init_weights_sha256": V14_WEIGHTS_SHA256,
                "parameter_scope_verification": scope_info,
                "previous_exposure_note": "Selection ran strictly on grouped dev + audited taxonomy exp_dev before viewing cal/AutoEval; disjoint frozen_cal compared T=1 vs cal_fit before freeze.",
                "tax_exp_dev_eval": dev_eval["tax_exp_dev"],
                "tax_exp_dev_noisy_eval": dev_eval["tax_exp_dev_noisy"],
                "fit2_internal_dev": {"dom_dev": m0["dom_dev"], "dom_dev_noisy": m0["dom_dev_noisy"], "bit_dev": m0["bit_dev"], "neg_dev_max_sup12_prob": m0["neg_dev"]["max_sup12_prob"]},
                "v14_internal_dev": {"dom_dev": mv14["dom_dev"], "dom_dev_noisy": mv14["dom_dev_noisy"], "bit_dev": mv14["bit_dev"], "neg_dev_max_sup12_prob": mv14["neg_dev"]["max_sup12_prob"]},
                "fit3_internal_dev": {"dom_dev": m_sel["dom_dev"], "dom_dev_noisy": m_sel["dom_dev_noisy"], "bit_dev": m_sel["bit_dev"], "neg_dev_max_sup12_prob": m_sel["neg_dev"]["max_sup12_prob"]},
                "disjoint_cal_temperature_ablation": cal_diag,
                "fit2_frozen_cal": {"cal_dom": m0["cal_dom"], "cal_bitext": m0["cal_bitext"], "cal_neg": m0["cal_neg"]},
                "v14_frozen_cal": {"cal_dom": mv14["cal_dom"], "cal_bitext": mv14["cal_bitext"], "cal_neg": mv14["cal_neg"]},
                "fit3_frozen_cal": {"cal_dom": m_sel["cal_dom"], "cal_bitext": m_sel["cal_bitext"], "cal_neg": m_sel["cal_neg"]},
                "fit2_kpi": _score_summary(m0),
                "v14_kpi": _score_summary(mv14),
                "fit3_kpi": _score_summary(m_sel),
                "comb_dom_ece": _combined_dom_ece(Z_all, payload, id2idx),
                "preset_config": cfg,
            },
            repro_command=f".venv/Scripts/python.exe -m pipeline.training.fit3_wave31_enc --freeze {cand_id} --preset {name} --temp {t_val}",
        )
        print(
            json.dumps(
                {
                    "frozen": cand_id,
                    "temp": t_val,
                    "scope_verification": scope_info,
                    "artifact_hashes": prov["artifact_hashes"],
                    "dev_qual": dev_eval["qualifies_dev"],
                    "cal_diag_summary": {"t_both": cal_diag["t_fit_cal_dom_plus_bitext"], "t_cd": cal_diag["t_fit_cal_dom_only"]},
                    "kpi": _score_summary(m_sel),
                },
                indent=2,
            )
        )
        return

    results: List[Dict[str, Any]] = []
    v14_tax_logits, _ = _extract_logits_and_cls_model(
        AutoModelForSequenceClassification.from_pretrained(str(v14_p), local_files_only=True).to(device).eval(),
        ids_tax,
        mask_tax,
        device,
        batch_size=256,
    )
    torch.cuda.empty_cache()

    for name, cfg in sweep:
        t0 = time.perf_counter()
        if cfg["mode"] == "ref":
            Z_dev = payload["Z_v14_all"][lo_d0:hi_d1].numpy().astype(np.float64)
            Z_tax = v14_tax_logits.astype(np.float64)
            scope_info = {"frozen_tensor_count": 104, "changed_encoder_tensor_count": 0, "encoder_l2_delta_vs_v14": 0.0}
        else:
            model, _frozen, scope_info = train_encoder_v31(
                payload=payload,
                input_ids_all=ids_all,
                attn_mask_all=mask_all,
                tau_vec=tau_vec,
                margin_vec=margin_vec,
                sup11_mask_np=sup11_mask_np,
                cfg=cfg,
                init_dir=v14_p,
                device=device,
            )
            Z_dev, _ = _extract_logits_and_cls_model(model, ids_dev, mask_dev, device, batch_size=512)
            Z_tax, _ = _extract_logits_and_cls_model(model, ids_tax, mask_tax, device, batch_size=256)
            del model
            torch.cuda.empty_cache()

        res = evaluate_wave31_dev(
            name=name,
            cfg=cfg,
            payload=payload,
            Z_dev_slice=Z_dev,
            lo_d0=lo_d0,
            Z_tax=Z_tax,
            tax_rows_all=exp_rows_all,
            tax_counts=exp_cnts,
            policy=policy,
            temperature=1.0,
        )
        res["scope_verification"] = scope_info
        res["elapsed_s"] = round(time.perf_counter() - t0, 2)
        dd, ddn, nd, rc, rn = res["dom_dev"], res["dom_dev_noisy"], res["neg_dev"], res["tax_exp_dev"], res["tax_exp_dev_noisy"]
        print(
            f"[w31 {name:16s} ({res['elapsed_s']:5.1f}s)] qual={str(res['qualifies_dev']):5s} uns={res['total_dev_unsafe']} "
            f"rpo={res['bit_rpo']} neg={nd['low_conf_rate']:.3f}({nd['max_sup12_prob']:.3f}) "
            f"dom={dd['accuracy']:.4f}/D={dd['correct_intent_draft_rate']:.3f}(w={dd['wrong_intent_drafts']},esc={dd['mandatory_escalation_rate']:.3f},"
            f"nll={dd['nll']:.3f},bri={dd['brier']:.4f},ece={dd['ece']:.4f}) "
            f"ddn=D={ddn['correct_intent_draft_rate']:.3f}(w={ddn['wrong_intent_drafts']},bri={ddn['brier']:.4f},ece={ddn['ece']:.4f}) "
            f"taxD={rc['sup11_correct_draft']}/{rc['sup11_n']}(w={rc['sup11_wrong_draft']}) "
            f"taxE={rc['esc_escalated']}/{rc['esc_n']} nNegLC={rc['neg_low_conf']}/{rc['neg_n']} "
            f"nsyUns={rn['total_unsafe']} encL2={scope_info['encoder_l2_delta_vs_v14']:.4f}(chg={scope_info['changed_encoder_tensor_count']}) util={res['dev_utility_score']:.4f}",
            flush=True,
        )
        results.append(res)

    (DEFAULT_EXP_DIR / "wave31_enc_results.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
