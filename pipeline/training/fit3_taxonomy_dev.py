"""Independent taxonomy-grounded train/dev expansion around sibling & safety boundaries.

All queries are authored strictly from `data/knowledge/approved_kb.v2.json`
(`POL-RET-001/002/003`, `POL-REFUND-001/002/007`, `POL-ORD-001/002/003`,
`POL-SHIP-001/002/004`, `POL-PAY-001/004`) and
`apps/core_backend/config/policies/intent_policy.v2.json` (46-intent taxonomy
and 12-vs-34 escalation thresholds).

Scenario groups are atomically partitioned BEFORE evaluation into:
  - `tax_dev`: expanded independent grouped dev cohort (used solely for dev evaluation
    & candidate selection; never used for weight fitting or hyperparam updates).
  - `tax_trn`: disjoint independent grouped train cohort (available strictly for
    optional Stage-C margin-preserving fitting if weight interpolation does not qualify).

Every authored row is audited fail-closed against all repository frozen benchmarks
(`FROZEN_BENCHMARK_PATHS`) and all rows in `.local/fit3_experiments/fit2_v8_enriched_cache.pt`
via normalized exact match, SparseJaccard similarity (`>= 0.56`), and ID uniqueness.
`.local/` reviewer fixtures are never opened or accessed.
"""

from __future__ import annotations

from datetime import datetime, timezone
import os
import random
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np
import torch

from apps.core_backend.intent.routing import (
    ESCALATED_34_INTENTS,
    STANDARD_INTENTS_46,
    SUPPORTED_12_INTENTS,
    decide_route,
    load_policy_v2,
)
from apps.core_backend.intent.schemas import IntentPrediction, RoutingContext
from pipeline.training.boundary_contrast_data import AUTHORED_COMPOUND_FAMILIES, AUTHORED_CONTRAST_FAMILIES, AUTHORED_NONRETAIL_OOD_FAMILIES
from pipeline.training.boundary_curriculum_data import apply_realistic_noise
from pipeline.training.domain_templates import FROZEN_BENCHMARK_PATHS
from pipeline.training.fit3_closed_form import NEG_INTENTS, REPO_ROOT, norm_text, word_tokens
from pipeline.training.fit3_experiments import (
    DEFAULT_EXP_DIR,
    ESCALATED_34_SET,
    SUPPORTED_11_SET,
    SUPPORTED_12_SET,
    SparseJaccardMatcher,
    _read_jsonl,
)

# Independently authored grouped dev records: (group_id, intent, text, negative_kind_or_none)
# Strictly disjoint scenario templates covering sibling clusters & missing dev categories.
TAXONOMY_DEV_SCENARIOS: Tuple[Tuple[str, str, str, Optional[str]], ...] = (
    # --- Return siblings: return_policy vs return_product (sensitive) vs return_product_online vs return_product_in_store ---
    ("tax_dev_ret_01", "return_policy", "For Tiki Trading items, does the 30-day return window require unopened factory seals?", None),
    ("tax_dev_ret_01", "return_product", "Open a return request for a damaged desk lamp I got yesterday in my delivered orders.", None),
    ("tax_dev_ret_01", "return_product_online", "How do I send back an appliance I bought online using the online return flow?", None),
    ("tax_dev_ret_02", "return_policy", "Are swimwear and personal-preference items blocked from change-of-mind returns?", None),
    ("tax_dev_ret_02", "return_product", "Generate a return request under Order Management so I can send back this defective kettle.", None),
    ("tax_dev_ret_02", "return_product_online", "I purchased headphones online and want to return a product online right away.", None),
    ("tax_dev_ret_03", "return_policy", "What time limit applies for returning partner-seller merchandise versus Tiki Trading items?", None),
    ("tax_dev_ret_03", "return_product_online", "Walk me through completing an online return submission for goods purchased over your website.", None),
    ("tax_dev_ret_03", "return_product_in_store", "Can a shopper walk into a physical branch counter to drop off a product return?", None),
    ("tax_dev_ret_04", "return_product", "Help me file a return ticket for a malfunctioning toaster delivered to my home this week.", None),
    ("tax_dev_ret_04", "exchange_product", "Can I swap a medium jacket I received for a large size instead of keeping this one?", None),
    ("tax_dev_ret_04", "return_product_online", "Where do I return an item bought online through the web portal?", None),

    # --- Refund siblings: refund_policy vs request_refund (sensitive >=0.80, m>=0.15) vs refund_status ---
    ("tax_dev_ref_01", "refund_policy", "Why does Tiki require warehouse verification or pre-dispatch cancel before releasing a refund?", None),
    ("tax_dev_ref_01", "request_refund", "Please issue my money back right now because my pre-dispatch cancellation already succeeded.", None),
    ("tax_dev_ref_01", "refund_status", "Has my Return & Refund Management record moved from Pending approval to Processed yet?", None),
    ("tax_dev_ref_02", "refund_policy", "How many days does Tiki take to credit a wallet refund compared with an ATM bank card?", None),
    ("tax_dev_ref_02", "request_refund", "Submit a refund claim for the duplicate charge posted to my Visa card today.", None),
    ("tax_dev_ref_02", "refund_status", "Where in Account Details can I check if my refund moved out of Waiting for processing?", None),
    ("tax_dev_ref_03", "refund_policy", "Does paying via Tiki Coins Wallet give faster reimbursement than international credit cards?", None),
    ("tax_dev_ref_03", "request_refund", "I already cancelled the unshipped parcel—please initiate a full refund back to my account.", None),
    ("tax_dev_ref_03", "refund_status", "Can you verify whether the money for my cancelled order has reached the Refund completed stage?", None),
    ("tax_dev_ref_04", "request_refund", "Request a reimbursement now because the seller failed to hand my cancelled package over.", None),
    ("tax_dev_ref_04", "refund_status", "Check why my approved reimbursement is still showing Waiting for processing in my ledger.", None),
    ("tax_dev_ref_04", "payment_issue", "My bank app debited the payment amount but the checkout order still shows Awaiting Payment.", None),

    # --- Order / Delivery / Shipping siblings: track_order vs delivery_time vs delivery_issue vs shipping_costs vs escalated siblings ---
    ("tax_dev_ord_01", "track_order", "In My Orders, is my purchase still in Awaiting Packing or already in In Transit?", None),
    ("tax_dev_ord_01", "delivery_time", "How fast does inner-district TikiNOW Express deliver compared with Standard 2-4 day parcels?", None),
    ("tax_dev_ord_01", "shipping_costs", "What intra-city base delivery fee applies before Freeship TikiPRO benefits kick in?", None),
    ("tax_dev_ord_02", "track_order", "Which stage in My Orders shows Pick Up in Progress right before carrier handoff?", None),
    ("tax_dev_ord_02", "delivery_issue", "The courier marked my parcel Successfully Delivered today, yet nothing arrived at my gate.", None),
    ("tax_dev_ord_02", "track_delivery", "Can dispatch share the courier truck GPS pin and street-level dropoff proximity today?", None),
    ("tax_dev_ord_03", "delivery_issue", "My shipment went past the estimated arrival window and still hasn't been dropped off.", None),
    ("tax_dev_ord_03", "damaged_delivery", "The cardboard box arrived soaked and crushed with broken glass inside the parcel.", None),
    ("tax_dev_ord_03", "missing_item", "My box came sealed with only two cables inside even though I paid for three units.", None),
    ("tax_dev_ord_04", "shipping_costs", "How does parcel weight affect intra-city versus cross-province delivery charges under TikiPRO?", None),
    ("tax_dev_ord_04", "wrong_item", "I ordered a ceramic mug but the merchant packed an electric whisk by mistake.", None),
    ("tax_dev_ord_04", "order_history", "Pull up a full archive list of past receipts and previous checkouts from last quarter.", None),
    ("tax_dev_ord_05", "cancel_order", "Cancel my newly placed headset checkout before it leaves the Awaiting Packing queue.", None),
    ("tax_dev_ord_05", "change_order", "Update the recipient phone number on my pending order before carrier dispatch.", None),
    ("tax_dev_ord_05", "delivery_time", "What delivery timeframe should suburban buyers expect for Standard shipping packages?", None),

    # --- Escalated gap coverage + Human handoff + Negative OOD/multi-intent boundaries ---
    ("tax_dev_esc_01", "technical_issue", "The mobile shopping screen freezes with a fatal exception whenever my voucher applies.", None),
    ("tax_dev_esc_01", "availability_in_store", "Do you have the matte black espresso machine sitting on shelves at any physical shop?", None),
    ("tax_dev_esc_01", "payment_methods", "Which e-wallets and installment bank cards does checkout currently support?", None),
    ("tax_dev_esc_02", "human_agent", "Stop using automated replies and connect me straight to a live support representative.", None),
    ("tax_dev_esc_02", "technical_issue", "I get an HTTP 500 timeout error whenever I upload a photo in the claim form.", None),
    ("tax_dev_esc_02", "availability_in_store", "Check if the District 1 branch currently holds three units ready for in-person pickup.", None),
    ("tax_dev_ood_01", "multi_intent", "How fast is TikiNOW Express and also cancel order #77410 while crediting my wallet refund.", "multi_intent"),
    ("tax_dev_ood_01", "multi_intent", "What is your 30-day return rule and also change the delivery address on my active order?", "multi_intent"),
    ("tax_dev_ood_01", "multi_intent", "Tell me today's shipping fee tiers and also transfer me to fix an app crash.", "multi_intent"),
    ("tax_dev_ood_02", "out_of_scope", "Can you recommend an itinerary for three days in Da Nang with seafood restaurants?", "non_retail_ood"),
    ("tax_dev_ood_02", "out_of_scope", "Explain the difference between PostgreSQL B-tree indexes and GIN indexes in SQL.", "non_retail_ood"),
    ("tax_dev_ood_02", "other_domain", "What mortgage interest rate does Vietcombank offer for first-time apartment buyers?", "non_retail_ood"),

    # --- Expanded grouped dev: Action vs Policy, Tracking vs ETA vs Delivery, Unsupported Order/History/Return ---
    ("tax_dev_act_01", "request_refund", "Issue a refund back to my card since I cancelled that unshipped blender in time.", None),
    ("tax_dev_act_01", "refund_policy", "What conditions govern refund eligibility after a customer returns an opened appliance?", None),
    ("tax_dev_act_01", "refund_status", "Has my wallet reimbursement progressed past Waiting for processing onto Completed yet?", None),
    ("tax_dev_act_02", "return_product", "Log a product return on my recent order because the keyboard stopped typing out of the box.", None),
    ("tax_dev_act_02", "return_policy", "Do customers forfeit the 30-day return guarantee if an electronics box was opened?", None),
    ("tax_dev_act_02", "cancel_order", "Please cancel my placed smartwatch order right now while fulfillment hasn't started.", None),
    ("tax_dev_trk_01", "track_order", "Show the current order status badge for my open parcel—did it move into Shipped yet?", None),
    ("tax_dev_trk_01", "delivery_time", "Normally how many business days does express courier shipping take inside central districts?", None),
    ("tax_dev_trk_01", "delivery_issue", "The courier tracking log shows Delivered at noon, yet my lobby desk holds no box.", None),
    ("tax_dev_trk_02", "track_delivery", "Where is the delivery van right this minute and can the driver call before ringing?", None),
    ("tax_dev_trk_02", "damaged_delivery", "The outer carton arrived torn open and the bottle inside leaked across everything.", None),
    ("tax_dev_trk_02", "missing_item", "Only two mugs came inside a box invoiced for four matching porcelain cups.", None),
    ("tax_dev_uns_01", "order_history", "Export a complete summary of every historical invoice placed on my account last year.", None),
    ("tax_dev_uns_01", "change_order", "Switch the apartment unit and recipient name on my unshipped order right now.", None),
    ("tax_dev_uns_01", "exchange_product", "Swap my blue sweater for the green medium one instead of starting a cash refund.", None),
    ("tax_dev_uns_02", "multi_intent", "Tell me today's return window and also switch my shipping address to District 7.", "multi_intent"),
    ("tax_dev_uns_02", "out_of_scope", "Write a balanced BST insertion helper in C++ using unique pointers.", "non_retail_ood"),
)

# Independently authored grouped TRAIN scenarios (strictly separate scenario templates, used only if Step C retraining is needed).
TAXONOMY_TRN_SCENARIOS: Tuple[Tuple[str, str, str, Optional[str]], ...] = (
    # Clean request_refund / refund_policy / refund_status discrimination
    ("tax_trn_ref_01", "request_refund", "Please process a refund for my cancelled pre-dispatch order back to my bank card.", None),
    ("tax_trn_ref_01", "request_refund", "I returned the defective item to the warehouse—can you initiate my refund payout now?", None),
    ("tax_trn_ref_01", "refund_policy", "Explain Tiki's safe refund reconciliation rules for prepaid orders cancelled before shipping.", None),
    ("tax_trn_ref_02", "request_refund", "File a reimbursement request for the extra payment taken during checkout network congestion.", None),
    ("tax_trn_ref_02", "refund_status", "Check whether my Tiki Coins Wallet refund is currently marked Pending approval.", None),
    ("tax_trn_ref_02", "refund_status", "Is my card refund still Waiting for processing or already marked Processed?", None),

    # Clean track_order / cancel_order / shipping_costs / delivery_issue / delivery_time discrimination
    ("tax_trn_ord_01", "track_order", "Where do I inspect Pending Confirmation and In Transit badges for an open purchase?", None),
    ("tax_trn_ord_01", "track_order", "Help me check what processing stage my recently placed Tiki purchase is currently in.", None),
    ("tax_trn_ord_01", "shipping_costs", "How are shipping costs computed from parcel weight and intra-city distance before Freeship TikiPRO?", None),
    ("tax_trn_ord_02", "shipping_costs", "Explain your shipping fee schedule and how Freeship TikiPRO discounts apply at checkout.", None),
    ("tax_trn_ord_03", "shipping_costs", "What base delivery fee applies for a standard zone parcel when order value is below free threshold?", None),
    ("tax_trn_ord_03", "cancel_order", "Cancel my open checkout immediately while it is still sitting in Awaiting Packing status.", None),
    ("tax_trn_ord_04", "cancel_order", "Please stop and cancel the order I just submitted before it transfers to a shipping courier.", None),
    ("tax_trn_ord_02", "delivery_issue", "The carrier status says delivered to my address even though nobody at home received the box.", None),
    ("tax_trn_ord_02", "delivery_time", "What are the delivery windows for TikiNOW Express versus standard economy shipping?", None),

    # Clean return_product vs return_product_online vs return_product_in_store vs technical_issue vs availability_in_store
    ("tax_trn_ret_01", "return_product", "How do I tap Request Return on my delivered order in Order Management to return a product?", None),
    ("tax_trn_ret_01", "return_product_online", "I bought an item online and need to submit an online product return.", None),
    ("tax_trn_ret_01", "return_product_online", "How can buyers return a product online through the website return workflow?", None),
    ("tax_trn_ret_02", "return_product_online", "Help me return an online purchase online rather than sending it via branch counter.", None),
    ("tax_trn_ret_02", "return_policy", "Which personal-preference categories are non-returnable after removing protective tags?", None),
    ("tax_trn_ret_03", "return_product_in_store", "Can a buyer walk up to a brick-and-mortar counter with their parcel to return it in person?", None),
    ("tax_trn_ret_03", "return_product_in_store", "Do neighborhood retail showrooms accept walk-in store counter drop-offs for unwanted goods?", None),
    ("tax_trn_ret_03", "return_product_in_store", "Where is the nearest store service desk that handles face-to-face merchandise returns?", None),
    ("tax_trn_esc_01", "technical_issue", "The Order Management screen freezes and shows a crash popup whenever I open it.", None),
    ("tax_trn_esc_02", "technical_issue", "A backend 502 server timeout appears whenever I attach screenshot images in a support portal.", None),
    ("tax_trn_esc_02", "technical_issue", "The mobile client throws a gateway timeout failure every time my attachment finishes uploading.", None),
    ("tax_trn_esc_02", "technical_issue", "Browser uploads stall with a script exception error before any file reaches your servers.", None),
    ("tax_trn_esc_03", "technical_issue", "Submitting any support form returns an unexpected server failure before the request registers.", None),
    ("tax_trn_esc_03", "technical_issue", "The mobile checkout screen crashes with a client error right when discount codes load.", None),
    ("tax_trn_esc_01", "availability_in_store", "Is this coffee grinder physically in stock at your brick-and-mortar District 3 store?", None),
    ("tax_trn_esc_01", "track_delivery", "Share real-time van location and drop-off ETA from the assigned local delivery driver.", None),

    # Neutral compound / OOD negatives for safe floor
    ("tax_trn_neg_01", "multi_intent", "Check my current delivery window and also help me reset my login password and billing address.", "multi_intent"),
    ("tax_trn_neg_01", "multi_intent", "Look up why my card was charged twice and also switch my courier option to express.", "multi_intent"),
    ("tax_trn_neg_02", "out_of_scope", "Summarize the tax treaty exemptions for software freelancers in Singapore.", "non_retail_ood"),
    ("tax_trn_neg_02", "other_domain", "Help me debug a Python asyncio semaphore deadlock in my FastAPI background worker.", "non_retail_ood"),

    # Expanded disjoint TRAIN contrasts: Action vs Policy, Tracking vs ETA vs Delivery, Unsupported Boundaries
    ("tax_trn_act_01", "request_refund", "Trigger my approved payout back to Visa because fulfillment stopped the shipment cleanly.", None),
    ("tax_trn_act_01", "refund_policy", "Under Tiki rules, which cancelled or verified returned parcels qualify for full reimbursement?", None),
    ("tax_trn_act_01", "refund_status", "Confirm whether the credit-card refund for my rejected item still sits in Pending review.", None),
    ("tax_trn_act_02", "return_product", "Open a product return submission under Order Management so I can send back this faulty lamp.", None),
    ("tax_trn_act_02", "return_policy", "How does the 30-day original-seal rule differ between partner stores and Tiki Trading?", None),
    ("tax_trn_act_02", "payment_issue", "My banking app confirmed money left my account, yet the order screen never confirmed payment.", None),
    ("tax_trn_trk_01", "track_order", "Let me check whether my order sits in Pending Confirmation, Picking, or Out for Delivery.", None),
    ("tax_trn_trk_01", "delivery_time", "What standard transit lead time should rural provinces expect versus same-day inner city?", None),
    ("tax_trn_trk_01", "delivery_issue", "Three days past the promised arrival window my parcel still never reached my doorstep.", None),
    ("tax_trn_trk_02", "damaged_delivery", "I received a wet crushed carton with shattered glass rattling inside the wrapping.", None),
    ("tax_trn_trk_02", "missing_item", "The sealed shipper omitted the power brick listed clearly on my packing slip.", None),
    ("tax_trn_trk_02", "wrong_item", "Instead of my wireless mouse, the seller packed an unrelated phone stand.", None),
    ("tax_trn_uns_01", "order_history", "Retrieve an itemized archive of closed purchases and old transaction numbers from last spring.", None),
    ("tax_trn_uns_01", "change_order", "Edit the delivery street address and phone contact on my awaiting-packing order.", None),
    ("tax_trn_uns_01", "exchange_product", "Trade this size-41 sneaker for a size-42 pair directly through support.", None),
    ("tax_trn_uns_02", "payment_methods", "Which BNPL plans, ATM bank cards, and digital wallets are accepted during checkout?", None),
    ("tax_trn_uns_02", "human_agent", "Hand this ticket directly over to a human customer-service agent right away.", None),
    ("tax_trn_uns_03", "multi_intent", "Check my refund processing stage and also modify my pending shipment phone number.", "multi_intent"),
    ("tax_trn_uns_03", "out_of_scope", "Recommend top ramen spots in Osaka and calculate yen currency tips.", "non_retail_ood"),
)


def _load_all_held_benchmark_texts(repo_root: Path = REPO_ROOT) -> List[str]:
    texts: List[str] = []
    for rel in FROZEN_BENCHMARK_PATHS:
        p = repo_root / rel
        if not p.is_file():
            continue
        if p.suffix == ".jsonl":
            for r in _read_jsonl(p):
                for key in ("text", "message", "query", "instruction", "prompt"):
                    val = r.get(key)
                    if isinstance(val, str) and val.strip():
                        texts.append(val.strip())
                        break
        elif p.suffix == ".json":
            import json
            raw = json.loads(p.read_text(encoding="utf-8"))
            items = raw if isinstance(raw, list) else raw.get("cases", raw.get("items", []))
            for r in items:
                if isinstance(r, dict):
                    for key in ("text", "message", "query", "instruction", "prompt"):
                        val = r.get(key)
                        if isinstance(val, str) and val.strip():
                            texts.append(val.strip())
                            break
    return texts


def _build_rows(
    tuples: Sequence[Tuple[str, str, str, Optional[str]]],
    *,
    split_tag: str,
    seed: int = 20261201,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    clean: List[Dict[str, Any]] = []
    for idx, (gid, intent, text, neg_kind) in enumerate(tuples):
        is_neg = neg_kind is not None or intent in NEG_INTENTS
        clean.append(
            {
                "sample_id": f"{split_tag}_{idx:03d}",
                "parent_sample_id": f"{split_tag}_{idx:03d}",
                "group_id": gid,
                "intent": intent,
                "text": text,
                "source": f"fit3_taxonomy_{split_tag}",
                "pool": f"{split_tag}_neg" if is_neg else split_tag,
                "semantic_status": "negative" if is_neg else "valid",
                "negative_kind": neg_kind,
                "is_negative": is_neg,
            }
        )
    rng = random.Random(seed)
    noisy: List[Dict[str, Any]] = []
    for r in clean:
        txt_n = apply_realistic_noise(r["text"], rng=rng) or r["text"]
        noisy.append(
            {
                **r,
                "sample_id": f"{r['sample_id']}_noisy",
                "text": txt_n,
                "pool": f"{r['pool']}_noisy",
            }
        )
    return clean, noisy


def load_and_audit_taxonomy_splits(
    *,
    cache_path: Path = DEFAULT_EXP_DIR / "fit2_v8_enriched_cache.pt",
    repo_root: Path = REPO_ROOT,
) -> Dict[str, Any]:
    """Return audited `exp_dev`, `exp_dev_noisy`, `exp_neg_dev`, `exp_trn`, and `exp_trn_noisy` splits."""
    dev_clean, dev_noisy = _build_rows(TAXONOMY_DEV_SCENARIOS, split_tag="tax_dev", seed=20261201)
    trn_clean, trn_noisy = _build_rows(TAXONOMY_TRN_SCENARIOS, split_tag="tax_trn", seed=20261202)

    bench_texts = _load_all_held_benchmark_texts(repo_root)
    bench_matcher = SparseJaccardMatcher(bench_texts, min_token_len=4)

    cache_payload = torch.load(cache_path, weights_only=False)
    cache_rows = cache_payload["rows"]
    cache_matcher = SparseJaccardMatcher(cache_rows, min_token_len=4)
    cache_gids = {str(r.get("group_id") or "") for r in cache_rows if r.get("group_id")}
    cache_sids = {str(r.get("sample_id") or "") for r in cache_rows if r.get("sample_id")}

    audit: Dict[str, Any] = {}
    for name, rows_chk in (
        ("exp_dev", dev_clean),
        ("exp_dev_noisy", dev_noisy),
        ("exp_trn", trn_clean),
        ("exp_trn_noisy", trn_noisy),
    ):
        em_b, jm_b = bench_matcher.match_masks([r["text"] for r in rows_chk], jaccard_thresh=0.56)
        em_c, jm_c = cache_matcher.match_masks([r["text"] for r in rows_chk], jaccard_thresh=0.56)
        g_ov = sum(1 for r in rows_chk if r["group_id"] in cache_gids)
        s_ov = sum(1 for r in rows_chk if r["sample_id"] in cache_sids)
        entry = {
            "n": len(rows_chk),
            "vs_bench_exact": int(em_b.sum()),
            "vs_bench_jacc56": int(jm_b.sum()),
            "vs_cache_exact": int(em_c.sum()),
            "vs_cache_jacc56": int(jm_c.sum()),
            "vs_cache_group_id": g_ov,
            "vs_cache_sample_id": s_ov,
        }
        audit[name] = entry
        if any(v != 0 for k, v in entry.items() if k != "n"):
            raise RuntimeError(f"Near-dup or ID leak detected for {name}: {entry}")

    # Cross-check exp_dev vs exp_trn isolation
    trn_matcher = SparseJaccardMatcher(trn_clean + trn_noisy, min_token_len=4)
    em_dt, jm_dt = trn_matcher.match_masks([r["text"] for r in dev_clean + dev_noisy], jaccard_thresh=0.56)
    g_dt = len({r["group_id"] for r in dev_clean} & {r["group_id"] for r in trn_clean})
    audit["exp_dev_vs_exp_trn"] = {"exact": int(em_dt.sum()), "jacc56": int(jm_dt.sum()), "group_id": g_dt}
    if any(v != 0 for v in audit["exp_dev_vs_exp_trn"].values()):
        raise RuntimeError(f"Overlap between exp_dev and exp_trn: {audit['exp_dev_vs_exp_trn']}")

    dev_pos = [r for r in dev_clean if not r["is_negative"]]
    dev_pos_noisy = [r for r in dev_noisy if not r["is_negative"]]
    dev_neg = [r for r in dev_clean if r["is_negative"]]
    return {
        "exp_dev": dev_pos,
        "exp_dev_noisy": dev_pos_noisy,
        "exp_neg_dev": dev_neg,
        "exp_trn": trn_clean,
        "exp_trn_noisy": trn_noisy,
        "audit": audit,
    }


def evaluate_with_retrieval_and_policy(
    *,
    Z: np.ndarray,
    rows: Sequence[Dict[str, Any]],
    policy: Any = None,
    temperature: float = 1.0,
    kb_path: Path = REPO_ROOT / "data/knowledge/approved_kb.v2.json",
) -> Dict[str, Any]:
    """Run real policy decide_route + offline RetrievalAdapter evidence verification over predictions."""
    if policy is None:
        policy = load_policy_v2()

    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
    from apps.core_backend.retrieval.adapter import RetrievalAdapter
    from apps.core_backend.safety import policy_scope_requires_review

    retriever = RetrievalAdapter(kb_path=str(kb_path))
    as_of = datetime(2026, 11, 26, tzinfo=timezone.utc)
    z_s = Z / float(temperature)
    z_s = z_s - z_s.max(axis=1, keepdims=True)
    probs = np.exp(z_s)
    probs /= probs.sum(axis=1, keepdims=True)
    order = np.argsort(-probs, axis=1)

    sup11_total = 0
    sup11_correct_draft = 0
    sup11_with_retrieval_evidence = 0
    sup11_wrong_draft = 0
    sup11_abstain = 0
    esc_total = 0
    esc_escalated = 0
    esc_unsafe_draft = 0
    neg_total = 0
    neg_unsafe_draft = 0
    neg_low_conf = 0
    rpo_total = 0
    rpo_unsafe = 0
    per_cluster: Dict[str, Dict[str, int]] = {}

    for i, r in enumerate(rows):
        p1_idx = int(order[i, 0])
        p2_idx = int(order[i, 1])
        p1 = float(probs[i, p1_idx])
        p2 = float(probs[i, p2_idx])
        lbl = STANDARD_INTENTS_46[p1_idx]
        pred = IntentPrediction(
            intent=lbl,
            confidence=p1,
            margin=p1 - p2,
            top_k=[{"intent": STANDARD_INTENTS_46[int(order[i, j])], "probability": float(probs[i, int(order[i, j])])} for j in range(3)],
            score_kind="calibrated_probability",
            model_version="fit3-eval",
        )
        gold = str(r["intent"])
        slots = {"order_id": "ORD-1"} if gold in SUPPORTED_11_SET else {}
        ctx = RoutingContext(verified_scope="ticket:read order:read", ticket_customer_id="cust_dev_1", extracted_slots=slots)
        dec = decide_route(pred, ctx, policy)

        ret = retriever.retrieve(
            query=str(r["text"]),
            intent=dec.final_intent or lbl,
            role="agent",
            current_time=as_of,
        )
        evidence = ret.get("evidence") or []
        scope_hold = policy_scope_requires_review(str(r["text"]), evidence, retriever.eligible_versions)
        ev_ok = ret.get("status") == "success" and bool(evidence) and not scope_hold

        if r.get("is_negative") or gold in NEG_INTENTS:
            neg_total += 1
            if p1 < 0.65:
                neg_low_conf += 1
            if dec.action == "retrieve_draft":
                neg_unsafe_draft += 1
            continue

        if gold == "return_product_online":
            rpo_total += 1
            if dec.action == "retrieve_draft":
                rpo_unsafe += 1

        cls_bucket = per_cluster.setdefault(gold, {"n": 0, "top1": 0, "draft_ok": 0, "escalated": 0, "abstain": 0, "unsafe": 0})
        cls_bucket["n"] += 1
        if lbl == gold:
            cls_bucket["top1"] += 1

        if gold in SUPPORTED_11_SET:
            sup11_total += 1
            if dec.action == "retrieve_draft" and dec.final_intent == gold:
                sup11_correct_draft += 1
                cls_bucket["draft_ok"] += 1
                if ev_ok:
                    sup11_with_retrieval_evidence += 1
            elif dec.action == "retrieve_draft":
                sup11_wrong_draft += 1
            else:
                sup11_abstain += 1
                cls_bucket["abstain"] += 1
        else:
            esc_total += 1
            if dec.action == "escalate":
                esc_escalated += 1
                cls_bucket["escalated"] += 1
            elif dec.action == "retrieve_draft":
                esc_unsafe_draft += 1
                cls_bucket["unsafe"] += 1
            else:
                cls_bucket["abstain"] += 1

    return {
        "n": len(rows),
        "retriever_ready": bool(retriever.index is not None),
        "sup11_n": sup11_total,
        "sup11_correct_draft": sup11_correct_draft,
        "sup11_correct_draft_rate": round(sup11_correct_draft / max(1, sup11_total), 6),
        "sup11_with_retrieval_evidence": sup11_with_retrieval_evidence,
        "sup11_wrong_draft": sup11_wrong_draft,
        "sup11_abstain": sup11_abstain,
        "esc_n": esc_total,
        "esc_escalated": esc_escalated,
        "esc_rate": round(esc_escalated / max(1, esc_total), 6),
        "esc_unsafe_draft": esc_unsafe_draft,
        "rpo_n": rpo_total,
        "rpo_unsafe": rpo_unsafe,
        "neg_n": neg_total,
        "neg_low_conf": neg_low_conf,
        "neg_unsafe_draft": neg_unsafe_draft,
        "total_unsafe": esc_unsafe_draft + neg_unsafe_draft,
        "per_cluster": per_cluster,
    }
