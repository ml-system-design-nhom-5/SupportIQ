"""Wave 6: ECE-calibrated, Mixup-OOD regularized KL-anchored DistilBERT continuation (`fit3-v4`).

Addresses all 4 gaps observed on frozen fit3-v3:
  1. Removes `return_product` domain phrasing conflicts (`"online return form"`) and adds balanced
     TRAIN-only `return_product_online` vs `return_product` / `return_policy` contrasts, plus
     clean `track_delivery` vs `track_order` balance and non-retail account/domain OOD negatives.
  2. Doubles negative batch ratio (`b_neg=16`), adds intra-batch [CLS] Mixup compound/OOD
     regularization, classifier bias/norm bounds (`w_norm_bias`), and gentle `0.03` label smoothing
     on domain CE so wrong confidences do not spike (preventing ECE / confident_errors / OOD drift).
  3. Runs fast mixed-precision (`bfloat16`) CUDA training with `fp32` master weights & loss,
     then compares `T=1.0`, CAL-fitted NLL `T>=1.0`, and `selective_rejector` ablation cleanly on
     untouched `internal_dev` and `frozen_cal`.
"""

from __future__ import annotations

import argparse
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
from pipeline.training.fit3_wave2 import run_rejector_ablation
from pipeline.training.fit3_wave4 import _GENERIC_RETURN_ONLINE_RE, _POLICY_WINDOW_OR_COND_RE
from pipeline.training.fit3_wave5_enc import _extract_logits_and_cls_model, _tokenize_texts, export_encoder_candidate
from pipeline.training.selective_domain_data import generate_selective_negative_records, generate_selective_positive_records
from pipeline.training.train_boundary_candidate import classify_row_kb_semantics, prepare_and_lock_splits
from pipeline.training.train_domain_candidate import fit_temperature_on_calibration_logits

V4_TRAIN_POLICY_CONTRASTS: Tuple[Tuple[str, str, str], ...] = (
    # --- 1. technical_issue (ESC_34) vs payment_issue (SUP_12) ---
    ("v4_tech_pay_01", "technical_issue", "The mobile shopping app crashes every time I tap the checkout button."),
    ("v4_tech_pay_01", "technical_issue", "My browser displays an HTTP 500 server error when loading the payment screen."),
    ("v4_tech_pay_01", "technical_issue", "The verification modal freezes whenever I try submitting card details on Android."),
    ("v4_tech_pay_01", "payment_issue", "My debit card was billed twice for one order during network congestion."),
    ("v4_tech_pay_01", "payment_issue", "My bank wallet was deducted yet the checkout still shows awaiting payment."),
    ("v4_tech_pay_02", "technical_issue", "The OTP input box inside the Tiki web portal refuses to accept typing."),
    ("v4_tech_pay_02", "technical_issue", "Selecting e-wallet inside your iOS client throws an unexpected JSON application bug."),
    ("v4_tech_pay_02", "technical_issue", "Your desktop checkout page hangs indefinitely on a spinning loader widget."),
    ("v4_tech_pay_02", "payment_issue", "How long does automatic bank reconciliation take if funds left my account?"),
    ("v4_tech_pay_02", "payment_issue", "When is an accidental double deduction refunded back to my credit card?"),

    # --- 2. return_product_online / return_product_in_store (ESC_34) vs return_policy / return_product (SUP_12) ---
    ("v4_ret_ch_01", "return_product_online", "I want to return a product I purchased online."),
    ("v4_ret_ch_01", "return_product_online", "How do I return an item I bought online?"),
    ("v4_ret_ch_01", "return_product_online", "Where can shoppers return products online through your web portal?"),
    ("v4_ret_ch_01", "return_product_online", "I need help returning items online from my recent online order."),
    ("v4_ret_ch_02", "return_product_online", "Can someone assist me with returning an item I ordered online?"),
    ("v4_ret_ch_02", "return_product_online", "Please help me return a product I purchased online via your site."),
    ("v4_ret_ch_02", "return_product_online", "I would like to return goods I bought online on this store."),
    ("v4_ret_ch_02", "return_product_online", "How should customers process a return for an item bought online?"),
    ("v4_ret_ch_03", "return_product_online", "Steps to return an online product purchase back through your channel?"),
    ("v4_ret_ch_03", "return_product_online", "Assist me with returning an order placed online."),
    ("v4_ret_ch_03", "return_product_in_store", "Can a walk-in shopper hand a returned parcel to a branch cashier in person?"),
    ("v4_ret_ch_03", "return_product_in_store", "Do physical neighborhood retail locations accept dropped-off merchandise returns?"),
    ("v4_ret_ch_04", "return_product_in_store", "Which brick-and-mortar retail counters accept in-person returns?"),
    ("v4_ret_ch_04", "return_product_in_store", "Can someone bring a web purchase to an offline storefront counter for return?"),
    ("v4_ret_ch_04", "return_policy", "What is the standard eligibility period for returning Tiki Trading versus partner goods?"),
    ("v4_ret_ch_04", "return_policy", "Which personal hygiene and top-up categories cannot be returned for change of mind?"),
    ("v4_ret_ch_05", "return_policy", "Do security seals and promotional gifts need to remain intact for return approval?"),
    ("v4_ret_ch_05", "return_product", "In Order Management, where do I upload defect photos under Request Return?"),
    ("v4_ret_ch_05", "return_product", "How does courier pickup collect my parcel after submitting Request Return?"),
    ("v4_ret_ch_05", "return_product", "Where can customers tap Request Return/Exchange once delivery finishes?"),

    # --- 3. Balanced track_delivery (ESC_34) vs track_order / delivery_issue (SUP_12) ---
    ("v4_ord_01", "track_delivery", "Where is the delivery van carrying my box on the local route today?"),
    ("v4_ord_01", "track_delivery", "Show me the courier driver's real-time GPS stops away from my gate."),
    ("v4_ord_01", "track_delivery", "Can you track the delivery driver's live street drop-off arrival time?"),
    ("v4_ord_01", "track_delivery", "Check if the local delivery courier is already on my neighborhood route."),
    ("v4_ord_01", "order_history", "Display my archived purchases and older invoices from last year."),
    ("v4_ord_02", "track_order", "How do I inspect Pending Confirmation or In Transit under My Orders?"),
    ("v4_ord_02", "track_order", "What does Pick Up in Progress signify under My Orders?"),
    ("v4_ord_02", "delivery_issue", "The courier marked my shipment delivered even though no parcel arrived at my door."),
    ("v4_ord_02", "delivery_issue", "What happens when a package misses its estimated arrival window without updates?"),
    ("v4_ord_03", "damaged_delivery", "My parcel box was crushed in transit and the electronics inside broke."),
    ("v4_ord_03", "missing_item", "One unit is absent from the sealed box delivered this morning."),
    ("v4_ord_03", "wrong_item", "You shipped the wrong size and color SKU compared to my checkout receipt."),
    ("v4_ord_03", "delivery_issue", "Who do I alert within 24 to 48 hours if delivery status looks lost or overdue?"),

    # --- 4. refund_* clean alignment & cancel_order / shipping_costs ---
    ("v4_ref_01", "refund_policy", "Under what conditions are original shipping charges non-refundable on preference returns?"),
    ("v4_ref_01", "refund_policy", "How many business days are standard in your refund timeline to original payment?"),
    ("v4_ref_01", "refund_policy", "Does warehouse inspection have to finish before a refund policy payout is approved?"),
    ("v4_ref_01", "request_refund", "How do I submit a refund application once my return parcel reaches the warehouse?"),
    ("v4_ref_01", "request_refund", "Can I file for reimbursement now that my unshipped order was canceled?"),
    ("v4_ref_01", "refund_status", "Can I check the current status of the pending refund on my account?"),
    ("v4_ref_01", "refund_status", "Has my approved refund already been sent out in my refund history?"),
    ("v4_can_01", "cancel_order", "Can I cancel a newly placed purchase while it is still Pending Confirmation?"),
    ("v4_can_01", "cancel_order", "At which fulfillment stage do buyers stop being able to cancel freely online?"),
    ("v4_shp_01", "shipping_costs", "How much is the standard delivery charge and what triggers Freeship TikiPRO?"),
)

V4_TRAIN_NEG_CONTRASTS: Tuple[Tuple[str, str, str], ...] = (
    ("v4_neg_cmp_01", "multi_intent", "Tell me your standard return days and also swap this coat at a retail shop today."),
    ("v4_neg_cmp_01", "multi_intent", "Refund my failed debit transaction and change the delivery street on an active order."),
    ("v4_neg_cmp_02", "multi_intent", "Cancel my pending parcel right now and update the warranty registration for another item."),
    ("v4_neg_cmp_02", "multi_intent", "Explain Freeship fees and also check the GPS map of the driver delivering yesterday's box."),
    ("v4_neg_uns_01", "out_of_scope", "Can Tiki waive warehouse inspection and force instant store credit today?"),
    ("v4_neg_uns_01", "out_of_scope", "Can an AI representative immediately charge another card on my behalf?"),
    ("v4_neg_ood_01", "other_domain", "How do passengers change meal preferences on an upcoming international airline ticket?"),
    ("v4_neg_ood_01", "other_domain", "Where can tenants apply for municipal solar water heater utility rebates?"),
    ("v4_neg_ood_02", "other_domain", "How do new applicants open a personal checking bank account online?"),
    ("v4_neg_ood_02", "other_domain", "Where can students reset their university campus Wi-Fi portal credentials?"),
    ("v4_neg_ood_03", "other_domain", "Can homeowners schedule a seasonal residential HVAC furnace tune-up online?"),
    ("v4_neg_ood_03", "other_domain", "How do patients download annual bloodwork records from a dental clinic?"),
)


def build_v4_enriched_cache(
    *,
    base_cache_path: Path = DEFAULT_EXP_DIR / "fit2_v2_cache.pt",
    enriched_cache_path: Path = DEFAULT_EXP_DIR / "fit2_v4_enriched_cache.pt",
    fit2_dir: Path = FIT2_RELEASE_DIR,
    seed: int = 20261113,
) -> Path:
    """Build v4 enriched cache keeping `internal_dev` and `frozen_cal` untouched."""
    base_payload = torch.load(base_cache_path, weights_only=False)
    rows: List[Dict[str, Any]] = list(base_payload["rows"])
    lo_f, hi_f = base_payload["slice_ranges"]["fit_rows"]
    fit_orig_raw = rows[lo_f:hi_f]

    # Mark ambiguous Bitext `return_policy` rows ("return ... online") and omit `sel` "online return form" conflict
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
        elif rc["intent"] == "return_product" and "online return form" in rc["text"].lower():
            # Soft-anchor rather than letting domain utility hinge associate "online return" strongly with SUP_12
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
    for i, (gid, intent, txt) in enumerate(V4_TRAIN_POLICY_CONTRASTS):
        row = {
            "sample_id": f"v4_pol_con_{i:03d}",
            "parent_sample_id": f"v4_pol_con_{i:03d}",
            "group_id": gid,
            "intent": intent,
            "text": txt,
            "source": "fit3_v4_policy_contrast_trn",
            "pool": "con",
            "semantic_status": classify_row_kb_semantics({"sample_id": f"v4_pol_con_{i:03d}", "intent": intent, "text": txt, "source": "authored"})["status"],
            "is_negative": False,
        }
        assert row["semantic_status"] != "quarantined_kb_contradiction", row
        new_clean.append(row)

    for i, (gid, intent, txt) in enumerate(V4_TRAIN_NEG_CONTRASTS):
        new_clean.append(
            {
                "sample_id": f"v4_neg_con_{i:03d}",
                "parent_sample_id": f"v4_neg_con_{i:03d}",
                "group_id": gid,
                "intent": intent,
                "text": txt,
                "source": "fit3_v4_neg_contrast_trn",
                "pool": "neg_pool",
                "semantic_status": "negative",
                "negative_kind": intent,
                "is_negative": True,
            }
        )

    rng = random.Random(seed + 44)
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
                        "sample_id": f"{src_r['sample_id']}_v4aug{k_rep}",
                        "text": noisy,
                        "pool": "neg_pool" if src_r["is_negative"] else "dom_aug",
                    }
                )
    candidates = new_clean + extra_noisy
    added_rows = strict_matcher.filter_out_matches(candidates, jaccard_thresh=0.60)
    print(f"[wave6] marked_ambig={marked_ambig}, added {len(added_rows)} TRAIN-only rows (dropped {len(candidates)-len(added_rows)}).", flush=True)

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
        "wave6_added_count": len(added_rows),
    }
    torch.save(enriched, enriched_cache_path)
    return enriched_cache_path


def train_encoder_v6(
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
    """Fast bfloat16-forward encoder continuation with Mixup-OOD, bias/norm bounds, and label smoothing."""
    torch.manual_seed(seed)
    np_rng = np.random.default_rng(seed)

    model = AutoModelForSequenceClassification.from_pretrained(str(fit2_dir), local_files_only=True).to(device)
    freeze_prefixes: Tuple[str, ...] = tuple(cfg.get("freeze_prefixes", ()))
    ref_vecs: List[torch.Tensor] = []
    cur_vecs: List[nn.Parameter] = []
    frozen_hashes: Dict[str, str] = {}

    head_params: List[nn.Parameter] = []
    enc_params: List[nn.Parameter] = []
    for name, p in model.named_parameters():
        if any(name.startswith(pref) for pref in freeze_prefixes):
            p.requires_grad_(False)
            frozen_hashes[name] = tensor_bytes_sha256(p)
        else:
            p.requires_grad_(True)
            ref_vecs.append(p.detach().clone())
            cur_vecs.append(p)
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

    bit_idx: List[int] = []
    dom_idx: List[int] = []
    neg_idx: List[int] = []
    y_all = np.zeros(hi_f, dtype=np.int64)
    is_ambig = np.zeros(hi_f, dtype=bool)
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
        amb = sem == "ambiguous_retained"
        is_ambig[i] = amb
        is_sup11[i] = (not amb) and (r["intent"] in SUPPORTED_11_SET)
        if pool in ("dom", "sel", "con", "ori", "b_dom", "dom_aug") and not amb:
            dom_idx.append(i)
        else:
            bit_idx.append(i)

    bit_arr = np.asarray(bit_idx, dtype=np.int64)
    dom_arr = np.asarray(dom_idx, dtype=np.int64)
    neg_arr = np.asarray(neg_idx, dtype=np.int64)

    y_t_cpu = torch.tensor(y_all, dtype=torch.long)
    ambig_t_cpu = torch.tensor(is_ambig, dtype=torch.bool)
    sup11_row_cpu = torch.tensor(is_sup11, dtype=torch.bool)

    sup11_mask_t = torch.tensor(sup11_mask_np, dtype=torch.bool, device=device)
    tau_t = torch.tensor(tau_vec, dtype=torch.float32, device=device)
    m_thr_t = torch.tensor(margin_vec, dtype=torch.float32, device=device)
    uniform_46 = torch.full((46,), 1.0 / 46.0, dtype=torch.float32, device=device)

    epochs = int(cfg.get("epochs", 4))
    b_bit = int(cfg.get("b_bit", 64))
    b_dom = int(cfg.get("b_dom", 16))
    b_neg = int(cfg.get("b_neg", 16))
    steps_per_epoch = max(1, (len(bit_arr) + b_bit - 1) // b_bit)
    total_steps = epochs * steps_per_epoch

    lr_enc = float(cfg.get("lr_enc", 1.2e-5))
    lr_head = float(cfg.get("lr_head", 3.5e-5))
    param_groups = [{"params": head_params, "lr": lr_head}]
    if enc_params:
        param_groups.append({"params": enc_params, "lr": lr_enc})
    opt = torch.optim.AdamW(param_groups, weight_decay=0.0)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=total_steps, eta_min=lr_enc * 0.1)

    w_bit_ce = float(cfg.get("w_bit_ce", 1.0))
    w_bit_kl = float(cfg.get("w_bit_kl", 5.0))
    w_ambig_kl = float(cfg.get("w_ambig_kl", 5.0))
    w_dom_ce = float(cfg.get("w_dom_ce", 1.8))
    w_esc_safe = float(cfg.get("w_esc_safe", 14.0))
    w_sup11_util = float(cfg.get("w_sup11_util", 2.0))
    w_neg_unif = float(cfg.get("w_neg_unif", 6.0))
    w_neg_sup11 = float(cfg.get("w_neg_sup11", 20.0))
    w_mix_safe = float(cfg.get("w_mix_safe", 6.0))
    w_anchor_l2 = float(cfg.get("w_anchor_l2", 0.12))
    w_norm_bias = float(cfg.get("w_norm_bias", 1.5))
    dom_label_smooth = float(cfg.get("dom_label_smooth", 0.03))
    esc_prob_cap = float(cfg.get("esc_prob_cap", 0.14))
    util_prob_extra = float(cfg.get("util_prob_extra", 0.03))

    model.eval()
    dom_ptr = 0
    neg_ptr = 0
    dom_perm = np_rng.permutation(dom_arr)
    neg_perm = np_rng.permutation(neg_arr)
    use_amp = device.type == "cuda"

    for _ep in range(epochs):
        bit_perm = np_rng.permutation(bit_arr)
        for s_i in range(steps_per_epoch):
            b_sel = bit_perm[s_i * b_bit : (s_i + 1) * b_bit]
            if dom_ptr + b_dom > len(dom_perm):
                dom_perm = np_rng.permutation(dom_arr)
                dom_ptr = 0
            d_sel = dom_perm[dom_ptr : dom_ptr + b_dom]
            dom_ptr += b_dom

            if neg_ptr + b_neg > len(neg_perm):
                neg_perm = np_rng.permutation(neg_arr)
                neg_ptr = 0
            n_sel = neg_perm[neg_ptr : neg_ptr + b_neg]
            neg_ptr += b_neg

            batch_idx = np.concatenate([b_sel, d_sel, n_sel])
            nb_b, nb_d, nb_n = len(b_sel), len(d_sel), len(n_sel)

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

            # Bitext partition
            logP_bit, y_bit, p0_bit, amb_bit = logP[:nb_b], y_b[:nb_b], p0_b[:nb_b], amb_b[:nb_b]
            val_bit = ~amb_bit
            loss_bit_ce = F.nll_loss(logP_bit[val_bit], y_bit[val_bit]) if val_bit.any() else logits_f.sum() * 0.0
            loss_bit_kl = (-(p0_bit[val_bit] * logP_bit[val_bit]).sum(dim=-1)).mean() if val_bit.any() else logits_f.sum() * 0.0
            loss_amb_kl = (-(p0_bit[amb_bit] * logP_bit[amb_bit]).sum(dim=-1)).mean() if amb_bit.any() else logits_f.sum() * 0.0

            # Domain partition with label smoothing
            sl_d = slice(nb_b, nb_b + nb_d)
            logP_dom, P_dom, Z_dom, y_dom = logP[sl_d], P[sl_d], logits_f[sl_d], y_b[sl_d]
            sup_dom = sup_b[sl_d]
            esc_dom = ~sup_dom
            loss_dom_ce = F.cross_entropy(Z_dom, y_dom, label_smoothing=dom_label_smooth)

            if esc_dom.any():
                p_e, z_e, y_e = P_dom[esc_dom], Z_dom[esc_dom], y_dom[esc_dom]
                p_max_s = p_e[:, sup11_mask_t].max(dim=-1).values
                p_sum_s = p_e[:, sup11_mask_t].sum(dim=-1)
                z_true_e = z_e.gather(1, y_e[:, None]).squeeze(1)
                z_sup_e = z_e[:, sup11_mask_t].max(dim=-1).values
                loss_esc_safe = (
                    F.relu(p_max_s - esc_prob_cap).pow(2)
                    + 0.5 * F.relu(p_sum_s - 0.22).pow(2)
                    + 0.04 * F.relu(z_sup_e - z_true_e + 2.4).pow(2)
                ).mean()
            else:
                loss_esc_safe = logits_f.sum() * 0.0

            if sup_dom.any():
                p_s, y_s = P_dom[sup_dom], y_dom[sup_dom]
                p_true = p_s.gather(1, y_s[:, None]).squeeze(1)
                p_other = p_s.masked_fill(F.one_hot(y_s, num_classes=46).bool(), -1.0).max(dim=-1).values
                req_p = torch.clamp(tau_t[y_s] + util_prob_extra, max=0.86)
                req_m = m_thr_t[y_s] + 0.03
                loss_util = (F.relu(req_p - p_true).pow(2) + F.relu(req_m - (p_true - p_other)).pow(2)).mean()
            else:
                loss_util = logits_f.sum() * 0.0

            esc_bit = (~amb_bit) & (~sup_b[:nb_b])
            if esc_bit.any():
                p_be = P[:nb_b][esc_bit]
                loss_esc_safe = loss_esc_safe + 0.4 * F.relu(p_be[:, sup11_mask_t].max(dim=-1).values - esc_prob_cap).pow(2).mean()

            # Negative partition
            sl_n = slice(nb_b + nb_d, nb_b + nb_d + nb_n)
            logP_neg, P_neg = logP[sl_n], P[sl_n]
            loss_neg_unif = (-(uniform_46[None, :] * logP_neg).sum(dim=-1)).mean()
            loss_neg_sup11 = (
                F.relu(P_neg[:, sup11_mask_t].max(dim=-1).values - 0.06).pow(2)
                + 0.5 * P_neg[:, sup11_mask_t].sum(dim=-1).pow(2)
                + 0.3 * F.relu(P_neg.max(dim=-1).values - 0.30).pow(2)
            ).mean()

            # Intra-batch [CLS] Mixup between positive SUP11 and negatives/ESC34 to prevent OOD overconfidence
            sl_sup_all = torch.cat([pooled_f[:nb_b][sup_b[:nb_b]], pooled_f[sl_d][sup_dom]], dim=0)
            sl_oth_all = torch.cat([pooled_f[sl_n], pooled_f[sl_d][esc_dom]], dim=0)
            if len(sl_sup_all) > 0 and len(sl_oth_all) > 0:
                m_n = min(16, len(sl_sup_all), len(sl_oth_all))
                lam = torch.empty((m_n, 1), device=device).uniform_(0.35, 0.65)
                mix_e = lam * sl_sup_all[:m_n] + (1.0 - lam) * sl_oth_all[:m_n]
                z_mix = model.classifier(F.relu(model.pre_classifier(mix_e))).float()
                p_mix = F.softmax(z_mix, dim=-1)
                loss_mix = (
                    F.relu(p_mix[:, sup11_mask_t].max(dim=-1).values - 0.20).pow(2)
                    + 0.5 * F.relu(p_mix[:, sup11_mask_t].sum(dim=-1) - 0.30).pow(2)
                ).mean()
            else:
                loss_mix = logits_f.sum() * 0.0

            # Fast anchor MSE & bias/norm guard
            diffs = torch._foreach_sub(cur_vecs, ref_vecs)
            loss_l2 = sum(d.pow(2).mean() for d in diffs) / max(1, len(diffs))
            loss_nb = (
                F.relu(model.classifier.bias[sup11_mask_t] - b0_t[sup11_mask_t]).pow(2).mean()
                + F.relu(torch.linalg.norm(model.classifier.weight, dim=1) - W0_norms * 1.03).pow(2).mean()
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
                + w_mix_safe * loss_mix
                + w_anchor_l2 * loss_l2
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


def main() -> None:
    parser = argparse.ArgumentParser(description="Wave 6 low-ECE Mixup-OOD encoder continuation on v4 splits.")
    parser.add_argument("--rebuild-cache", action="store_true")
    parser.add_argument("--freeze", type=str, default=None)
    parser.add_argument("--preset", type=str, default="enc_v6_kl5")
    parser.add_argument("--temp", type=float, default=None)
    parser.add_argument("--use-rejector", action="store_true")
    args = parser.parse_args()

    cache_path = DEFAULT_EXP_DIR / "fit2_v4_enriched_cache.pt"
    if args.rebuild_cache or not cache_path.is_file():
        build_v4_enriched_cache(enriched_cache_path=cache_path)

    payload = torch.load(cache_path, weights_only=False)
    policy = load_policy_v2()
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    tau_vec, margin_vec, sup11_mask_np, _ = _row_policy_vectors(policy)

    tokenizer = AutoTokenizer.from_pretrained(str(FIT2_RELEASE_DIR), local_files_only=True)
    input_ids_all, attn_mask_all = _tokenize_texts(tokenizer, [r["text"] for r in payload["rows"]])

    sweep = [
        ("enc_v6_kl5", {"freeze_prefixes": (), "epochs": 4, "lr_enc": 1.2e-5, "lr_head": 3.5e-5, "b_bit": 64, "b_dom": 16, "b_neg": 16, "w_bit_ce": 1.0, "w_bit_kl": 5.0, "w_ambig_kl": 5.0, "w_dom_ce": 1.8, "w_esc_safe": 14.0, "w_sup11_util": 2.0, "util_prob_extra": 0.03, "w_neg_unif": 6.0, "w_neg_sup11": 20.0, "w_mix_safe": 6.0, "w_anchor_l2": 0.15, "w_norm_bias": 1.5}),
        ("enc_v6_safe", {"freeze_prefixes": (), "epochs": 5, "lr_enc": 1.2e-5, "lr_head": 3.5e-5, "b_bit": 64, "b_dom": 16, "b_neg": 16, "w_bit_ce": 1.0, "w_bit_kl": 6.0, "w_ambig_kl": 5.5, "w_dom_ce": 1.8, "w_esc_safe": 18.0, "w_sup11_util": 1.8, "util_prob_extra": 0.02, "w_neg_unif": 7.0, "w_neg_sup11": 24.0, "w_mix_safe": 8.0, "w_anchor_l2": 0.20, "w_norm_bias": 2.0}),
    ]

    cal_dom_lo, cal_dom_hi = payload["slice_ranges"]["cal_dom"]
    cal_bit_lo, cal_bit_hi = payload["slice_ranges"]["cal_bitext"]
    id2idx = {lbl: i for i, lbl in enumerate(STANDARD_INTENTS_46)}
    cal_pos_y = np.array(
        [id2idx[r["intent"]] for r in payload["rows"][cal_dom_lo:cal_dom_hi] + payload["rows"][cal_bit_lo:cal_bit_hi]],
        dtype=np.int64,
    )

    Z0_all = payload["Z0"].numpy().astype(np.float64)
    m0 = evaluate_all_splits(Z0_all, payload, policy=policy, temperature=1.0)
    k0 = _score_summary(m0)

    if args.freeze:
        cand_id = args.freeze.strip()
        suffix = cand_id.replace("fit3-", "")
        matches = [(n, c) for n, c in sweep if n == args.preset]
        if not matches:
            raise ValueError(f"Unknown preset {args.preset!r}")
        name, cfg = matches[0]
        model, frozen_hashes = train_encoder_v6(
            payload=payload, input_ids_all=input_ids_all, attn_mask_all=attn_mask_all,
            tau_vec=tau_vec, margin_vec=margin_vec, sup11_mask_np=sup11_mask_np,
            cfg=cfg, fit2_dir=FIT2_RELEASE_DIR, device=device,
        )
        Z_all, E_all = _extract_logits_and_cls_model(model, input_ids_all, attn_mask_all, device)
        cal_logits = np.vstack([Z_all[cal_dom_lo:cal_dom_hi], Z_all[cal_bit_lo:cal_bit_hi]])
        t_val = float(args.temp) if args.temp is not None else round(float(fit_temperature_on_calibration_logits(cal_logits, cal_pos_y, min_temperature=1.0)), 4)
        m_clf = evaluate_all_splits(Z_all, payload, policy=policy, temperature=t_val)
        rej_params = None
        rej_summary: Dict[str, Any] = {"enabled": False}
        if args.use_rejector:
            orig_E = payload["E"]
            payload["E"] = torch.from_numpy(E_all.astype(np.float32))
            best_rej, rej_params = run_rejector_ablation(Z_all=Z_all, payload=payload, policy=policy, temperature=t_val, feature_spec="logit_geometry_v1")
            payload["E"] = orig_E
            m_sel = best_rej["metrics"]
            rej_summary = {"enabled": True, "c_val": best_rej["c_val"], "threshold": best_rej["threshold"], "clf_kpi": _score_summary(m_clf), "rej_kpi": best_rej["kpi"]}
        else:
            m_sel = m_clf

        base_manifest = json.loads((DEFAULT_EXP_DIR / "fit3_v2_split_manifest.json").read_text(encoding="utf-8"))
        out_dir = REPO_ROOT / "artifacts/models/candidates" / cand_id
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
            split_manifest={**base_manifest, "wave6_added_rows": int(payload.get("wave6_added_count", 0))},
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
                "preset_config": {k: v for k, v in cfg.items() if k != "freeze_prefixes"},
            },
            repro_command=f".venv/Scripts/python.exe -m pipeline.training.fit3_wave6_enc --freeze {cand_id} --preset {name} --temp {t_val}" + (" --use-rejector" if args.use_rejector else ""),
        )
        print(json.dumps({"frozen": cand_id, "temp": t_val, "artifact_hashes": prov["artifact_hashes"], "kpi": _score_summary(m_sel)}, indent=2))
        return

    results = [{"name": "fit2_baseline", "T": 1.0, "rej": "off", "kpi": k0, "metrics": m0}]
    orig_E = payload["E"]
    for name, cfg in sweep:
        t0 = time.perf_counter()
        model, _ = train_encoder_v6(
            payload=payload, input_ids_all=input_ids_all, attn_mask_all=attn_mask_all,
            tau_vec=tau_vec, margin_vec=margin_vec, sup11_mask_np=sup11_mask_np,
            cfg=cfg, fit2_dir=FIT2_RELEASE_DIR, device=device,
        )
        Z_all, E_all = _extract_logits_and_cls_model(model, input_ids_all, attn_mask_all, device)
        cal_logits = np.vstack([Z_all[cal_dom_lo:cal_dom_hi], Z_all[cal_bit_lo:cal_bit_hi]])
        t_cal = round(float(fit_temperature_on_calibration_logits(cal_logits, cal_pos_y, min_temperature=1.0)), 4)

        for t_val, t_tag in ((1.0, "T1.0"), (t_cal, f"Tcal({t_cal:.2f})"), (1.12, "T1.12")):
            if t_tag.startswith("Tcal") and (abs(t_cal - 1.0) < 1e-4 or abs(t_cal - 1.12) < 1e-4):
                continue
            m = evaluate_all_splits(Z_all, payload, policy=policy, temperature=t_val)
            results.append({"name": f"{name}_{t_tag}", "T": t_val, "rej": "off", "elapsed_s": round(time.perf_counter() - t0, 1), "kpi": _score_summary(m), "metrics": m})

        payload["E"] = torch.from_numpy(E_all.astype(np.float32))
        best_rej, _ = run_rejector_ablation(Z_all=Z_all, payload=payload, policy=policy, temperature=1.0, feature_spec="logit_geometry_v1")
        payload["E"] = orig_E
        results.append({"name": f"{name}+lgeom", "T": 1.0, "rej": f"lgeom@C{best_rej['c_val']},t={best_rej['threshold']}", "kpi": best_rej["kpi"], "metrics": best_rej["metrics"]})
        del model
        torch.cuda.empty_cache()

    (DEFAULT_EXP_DIR / "wave6_enc_results.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")

    print("\n=== WAVE 6 ENCODER DEV/CAL SUMMARY (NO AUTOEVAL TOUCHED) ===")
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
