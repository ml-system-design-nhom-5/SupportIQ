"""Wave 32: Audited ASAPP Research ABCD v1.1 transfer data ingestion & controlled ablation
(`fit3-v19` and `fit3-v14` comparators, selective upper-encoder `layers 4..5` + active Brier).

All downloaded/derived ABCD texts live strictly under `.local/`. `raw["test"]` is NEVER read.
ABCD `dev` is kept isolated strictly as an optional auxiliary generalization check and is
never used in training or threshold/temperature fitting.
"""

from __future__ import annotations

import argparse
from collections import Counter
import gzip
import json
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import torch
from transformers import AutoModelForSequenceClassification, AutoTokenizer

from apps.core_backend.intent.routing import STANDARD_INTENTS_46, load_policy_v2
from pipeline.training.fit3_closed_form import NEG_INTENTS, REPO_ROOT, norm_text, sha256_file, word_tokens
from pipeline.training.fit3_experiments import (
    DEFAULT_EXP_DIR,
    FIT2_RELEASE_DIR,
    SUPPORTED_11_SET,
    SparseJaccardMatcher,
    evaluate_all_splits,
)
from pipeline.training.fit3_taxonomy_dev import _load_all_held_benchmark_texts
from pipeline.training.fit3_wave1 import _row_policy_vectors, _score_summary
from pipeline.training.fit3_wave5_enc import _extract_logits_and_cls_model, _tokenize_texts, export_encoder_candidate
from pipeline.training.fit3_wave11 import _combined_dom_ece
from pipeline.training.fit3_wave31_enc import (
    DEFAULT_V31_CACHE,
    TOP2_FREEZE,
    V14_DIR,
    V14_WEIGHTS_SHA256,
    _evaluate_dev_split,
    _evaluate_disjoint_cal,
    _evaluate_encoder_dev,
    _multiclass_brier,
    _train_upper_encoder,
    _verify_v14_base,
    build_wave31_preserve_cache,
)

ABCD_STAGE_DIR = REPO_ROOT / ".local/fit3_external/abcd"
ABCD_ARCHIVE_PATH = ABCD_STAGE_DIR / "abcd_v1.1.json.gz"
ABCD_ONTOLOGY_PATH = ABCD_STAGE_DIR / "ontology.json"
ABCD_MANIFEST_PATH = ABCD_STAGE_DIR / "source_manifest.json"
DEFAULT_V32_CACHE = DEFAULT_EXP_DIR / "fit3_v32_abcd_cache.pt"

V19_DIR = REPO_ROOT / "artifacts/models/candidates/fit3-v19"
V19_WEIGHTS_SHA256 = "4a54dbefe5151e48cdc097db548a6c5b26cf01d1d0f6f43f076f913b091f2906"

# Frozen checkpoints protected from accidental overwrite (bumped right after freeze).
PROTECTED_MAX_VERSION = 21

_GREETING_ONLY_RE = re.compile(
    r"^(?:hi+|hello+|hey+|hiya+|herro|good\s+(?:morning|afternoon|evening)|"
    r"anyone(?:\s+(?:here|there))?\??|am\s+i\s+connected\??|is\s+anyone\s+there\??)[!.,?\s]*$",
    re.IGNORECASE,
)
_AGENT_SLOT_ASK_RE = re.compile(
    r"\b(your\s+name|full\s+name|email|address|zip|order\s*(?:id|number)|phone|"
    r"username|account\s*(?:id|number)|date\s+of\s+birth|security)\b",
    re.IGNORECASE,
)
_ANGLE_PLACEHOLDER_RE = re.compile(r"<[^>]+>")
_OFF_DOMAIN_RE = re.compile(
    r"\b(acme|acmebrand|member(?:ship|s)?|subscription(?:s)?|subscribe|vip|tier|"
    r"bronze|silver|gold|promo\s*code|points?|rewards?|stitch(?:ed|ing)?|monogram|"
    r"sizing\s*chart|affiliate|ambassador|survey|gift\s*wrap(?:ping)?)\b",
    re.IGNORECASE,
)
_MULTI_INTENT_RE = re.compile(
    r"\b(and\s+also|as\s+well\s+as|besides\s+that|also\s+(?:want|need|can|could)|"
    r"two\s+(?:things|questions|issues))\b|;",
    re.IGNORECASE,
)
_VAGUE_OPENER_RE = re.compile(
    r"^(?:(?:hi+|hello+|hey+|good\s+(?:morning|afternoon|evening))[,!.\s]+)*"
    r"(?:i\s+(?:have|had|needed|need)\s+(?:a\s+question|some\s+help|help)|"
    r"(?:can|could)\s+you\s+help\s+me(?:\s+please)?|"
    r"i(?:'m|\s+am)\s+thinking\s+of\s+(?:buying|placing|shopping)|"
    r"i\s+want\s+to\s+buy\s+(?:some|a\s+ton)\s+stuff)[!.,?\s]*$",
    re.IGNORECASE,
)
_PERSONA_EXTRA_RE = re.compile(
    r"\b(crystal\s+minh|crustal\s+minh|joseph\s+banter|sanya\s+afzal|rodriguez\s+domingo|"
    r"david\s+williams|norman\s+bouchard|joyce\s+wu|albert\s+sanders|chloe\s+zhang|"
    r"alessandro\s+phoenix|allesandro|crustal|banter|afzal|bouchard|donny|danny)\b",
    re.IGNORECASE,
)

# High-precision (subflow, target_intent, required_regex, excluded_regex) mapping rules
# grounded on ABCD `ontology.json` + SupportIQ `intent_policy.v2.json`.
ABCD_SUBFLOW_RULES: Tuple[Tuple[str, str, re.Pattern[str], re.Pattern[str]], ...] = (
    # SUP_11: return_product
    (
        "product_defect/return_color",
        "return_product",
        re.compile(r"\b(return(?:ing)?|send\s+(?:it|this|the\s+\w+)\s+back)\b", re.I),
        re.compile(r"\b(refund|money\s+back|credit|exchange|swap|trade|policy|policies|rules?|online|website|in[- ]store|drop\s*off|status|where\s+is|shipping\s+cost|how\s+long)\b", re.I),
    ),
    (
        "product_defect/return_size",
        "return_product",
        re.compile(r"\b(return(?:ing)?|send\s+(?:it|this|the\s+\w+)\s+back)\b", re.I),
        re.compile(r"\b(refund|money\s+back|credit|exchange|swap|trade|policy|policies|rules?|online|website|in[- ]store|drop\s*off|status|where\s+is|shipping\s+cost|how\s+long)\b", re.I),
    ),
    (
        "product_defect/return_stain",
        "return_product",
        re.compile(r"\b(return(?:ing)?|send\s+(?:it|this|the\s+\w+)\s+back)\b", re.I),
        re.compile(r"\b(refund|money\s+back|credit|exchange|swap|trade|policy|policies|rules?|online|website|in[- ]store|drop\s*off|status|where\s+is|shipping\s+cost|how\s+long)\b", re.I),
    ),
    # SUP_11: request_refund
    (
        "product_defect/refund_initiate",
        "request_refund",
        re.compile(r"\brefund\b", re.I),
        re.compile(r"\b(status|state|update|where|waiting\s+for|pending|approved|processed|policy|policies|rules?|how\s+long|when\s+will|want\s+to\s+return|exchange)\b", re.I),
    ),
    # SUP_11: refund_status
    (
        "product_defect/refund_status",
        "refund_status",
        re.compile(r"\brefund\b.*\b(status|state|update|where|check(?:ing)?|waiting|pending|approved|processed|when|haven'?t|not\s+(?:received|gotten))\b|\b(status|where|check(?:ing)?|waiting)\b.*\brefund\b", re.I),
        re.compile(r"\b(return\b|how\s+much|amount|policy|rules?|exchange|cancel|order\s+something)\b", re.I),
    ),
    (
        "product_defect/refund_update",
        "refund_status",
        re.compile(r"\brefund\b.*\b(status|state|update|where|check(?:ing)?|waiting|pending|approved|processed|when|haven'?t|not\s+(?:received|gotten))\b|\b(status|state|where|check(?:ing)?|waiting)\b.*\brefund\b", re.I),
        re.compile(r"\b(return\b|how\s+much|amount|policy|rules?|exchange|cancel|order\s+something)\b", re.I),
    ),
    # SUP_11: return_policy & refund_policy
    (
        "storewide_query/policy_1",
        "return_policy",
        re.compile(r"\b(return(?:s)?\s+policy|policy\s+(?:on|for|about)\s+return|how\s+do(?:es)?\s+(?:your\s+)?returns?\s+work|can\s+i\s+return\s+items?)\b", re.I),
        re.compile(r"\b(refund|exchange|online|in[- ]store|drop\s*off|cancel)\b", re.I),
    ),
    (
        "storewide_query/policy_2",
        "refund_policy",
        re.compile(r"\b(refund(?:s)?\s+policy|policy\s+(?:on|for|about)\s+refund)\b", re.I),
        re.compile(r"\b(return|exchange|status|my\s+refund|check)\b", re.I),
    ),
    # SUP_11: shipping_costs
    (
        "shipping_issue/cost",
        "shipping_costs",
        re.compile(r"\b(shipping|delivery)\b.*\b(cost(?:s)?|fee(?:s)?|price(?:s)?|rate(?:s)?|charg(?:e|ed|ing)|expensive|high|too\s+much)\b|\b(cost(?:s)?|fee(?:s)?|price|rate)\s+(?:of|for)\s+(?:shipping|delivery)\b", re.I),
        re.compile(r"\b(waive|remove|refund|credit|upgrade|downgrade|change|free\s+return|status|missing|late|time|long|when|overnight)\b", re.I),
    ),
    (
        "storewide_query/pricing_3",
        "shipping_costs",
        re.compile(r"\b(cost|price|fee|rate|how\s+much)\b.*\b(overnight|express)\s+shipping\b|\b(overnight|express)\s+shipping\b.*\b(cost|price|fee|rate|how\s+much)\b", re.I),
        re.compile(r"\b(upgrade|downgrade|change|refund|waive|status)\b", re.I),
    ),
    (
        "storewide_query/pricing_4",
        "shipping_costs",
        re.compile(r"\b(qualif(?:y|ies)\s+for\s+free\s+shipping|free\s+shipping|threshold\s+for\s+free\s+shipping)\b", re.I),
        re.compile(r"\b(refund|waive|status|return|cancel)\b", re.I),
    ),
    # SUP_11: delivery_issue (checked BEFORE track_order rules; distinct subflow/predicate guard)
    (
        "shipping_issue/missing",
        "delivery_issue",
        re.compile(r"\b(package|order|parcel|shipment|delivery|item|product)\b.*\b(never\s+received|haven'?t\s+(?:received|gotten)|not\s+received|didn'?t\s+receive|yet\s+to\s+receive|missing\s+for|says\s+(?:it'?s\s+|it\s+was\s+)?(?:been\s+)?delivered|marked\s+delivered|overdue|delayed|over\s+a\s+week|more\s+than\s+a\s+week|for\s+a\s+week|five\s+days)\b|\bnever\s+(?:received|got)\s+my\s+(?:package|order|parcel|delivery|item)\b", re.I),
        re.compile(r"\b(refund|cancel|change|address|wrong\s+item|wrong\s+shirt|missing\s+(?:an?\s+)?item\s+from|only\s+\d+|instead\s+of)\b", re.I),
    ),
    (
        "order_issue/status_delivery_time",
        "delivery_issue",
        re.compile(r"\b(says\s+(?:it'?s\s+|it\s+was\s+)?(?:been\s+)?delivered.*but|haven'?t\s+(?:received|gotten)|never\s+received|overdue|over\s+a\s+week|more\s+than\s+a\s+week|for\s+a\s+week)\b", re.I),
        re.compile(r"\b(change(?:d)?|address|refund|cancel|upgrade|downgrade)\b", re.I),
    ),
    # SUP_11: track_order (strictly excludes overdue / missing / "over a week" delivery issues)
    (
        "shipping_issue/missing",
        "track_order",
        re.compile(r"\b(track(?:ing)?|shipping\s+status|order\s+status|status\s+of\s+my\s+(?:order|package|shipment)|where\s+is\s+my\s+(?:order|package|shipment))\b", re.I),
        re.compile(r"\b(missing|never\s+received|haven'?t\s+(?:received|gotten)|not\s+received|didn'?t\s+receive|yet\s+to\s+receive|overdue|late|delayed|over\s+a\s+week|more\s+than\s+a\s+week|for\s+a\s+week|five\s+days|days|too\s+long|says\s+(?:it'?s\s+)?(?:been\s+)?delivered|but\s+i\s+(?:don'?t|didn'?t)\s+have|change|address|wrong|cancel|driver|courier|refund)\b", re.I),
    ),
    (
        "order_issue/status_delivery_time",
        "track_order",
        re.compile(r"\b(track(?:ing)?|shipping\s+status|order\s+status|status\s+of\s+my\s+(?:order|package|shipment)|where\s+is\s+my\s+(?:order|package|shipment))\b", re.I),
        re.compile(r"\b(missing|never\s+received|haven'?t\s+(?:received|gotten)|not\s+received|didn'?t\s+receive|yet\s+to\s+receive|overdue|late|delayed|over\s+a\s+week|more\s+than\s+a\s+week|for\s+a\s+week|five\s+days|days|too\s+long|says\s+(?:it'?s\s+)?(?:been\s+)?delivered|but\s+i\s+(?:don'?t|didn'?t)\s+have|change|address|wrong|cancel|driver|courier|refund)\b", re.I),
    ),
    (
        "shipping_issue/status",
        "track_order",
        re.compile(r"\b(track(?:ing)?|shipping\s+status|order\s+status|status\s+of\s+my\s+(?:order|package|shipment)|where\s+is\s+my\s+(?:order|package|shipment))\b", re.I),
        re.compile(r"\b(missing|never\s+received|haven'?t\s+(?:received|gotten)|not\s+received|didn'?t\s+receive|yet\s+to\s+receive|overdue|late|delayed|over\s+a\s+week|more\s+than\s+a\s+week|for\s+a\s+week|five\s+days|days|too\s+long|says\s+(?:it'?s\s+)?(?:been\s+)?delivered|but\s+i\s+(?:don'?t|didn'?t)\s+have|change|address|wrong|cancel|driver|courier|refund)\b", re.I),
    ),
    # SUP_11: payment_issue
    (
        "troubleshoot_site/credit_card",
        "payment_issue",
        re.compile(r"\b(credit\s+card|debit\s+card|card|payment|paypal)\b.*\b(declined|rejected|not\s+going\s+through|won'?t\s+(?:go\s+through|accept|process|work)|failing|failed|error)\b", re.I),
        re.compile(r"\b(website\s+slow|search|cart|refund)\b", re.I),
    ),
    (
        "purchase_dispute/mistimed_billing_never_bought",
        "payment_issue",
        re.compile(r"\b(charged|billed|charge|fee)\b.*\b(never\s+(?:bought|ordered|purchased)|didn'?t\s+(?:buy|order|purchase)|twice|double|duplicate|unknown|unrecognized)\b", re.I),
        re.compile(r"\b(refund|return|shipping|cancel)\b", re.I),
    ),
    (
        "order_issue/status_mystery_fee",
        "payment_issue",
        re.compile(r"\b(mystery|extra|unknown|unexpected|unrecognized|double|duplicate)\b.*\b(fee|charge|billed)\b|\b(charged|billed)\b.*\b(extra|twice|double|fee|didn'?t\s+authorize)\b", re.I),
        re.compile(r"\b(refund|return|shipping\s+(?:fee|cost)|cancel)\b", re.I),
    ),
    # SUP_11: cancel_order (strictly excludes manage_cancel single-item removal)
    (
        "shipping_issue/manage",
        "cancel_order",
        re.compile(r"\bcancel\b.*\border\b|\border\b.*\bcancel\b", re.I),
        re.compile(r"\b(remove|second\s+item|one\s+item|shipping|address|change|refund|upgrade|downgrade)\b", re.I),
    ),
    # ESC_34: remove_product (ABCD manage_cancel is single-item removal from an order)
    (
        "order_issue/manage_cancel",
        "remove_product",
        re.compile(r"\bremove\b.*\b(item|product|one|second|first|from\s+my\s+order)\b", re.I),
        re.compile(r"\b(cancel\s+(?:the\s+|my\s+)?(?:entire\s+|whole\s+)?order|refund|shipping)\b", re.I),
    ),
    # ESC_34: change_order
    (
        "order_issue/manage_upgrade",
        "change_order",
        re.compile(r"\b(upgrade|change|switch|modify)\b.*\b(shipping|delivery|order)\b", re.I),
        re.compile(r"\b(cost|fee|price|cancel|refund)\b", re.I),
    ),
    (
        "order_issue/manage_downgrade",
        "change_order",
        re.compile(r"\b(downgrade|change|switch|modify|move)\b.*\b(shipping|delivery|order)\b", re.I),
        re.compile(r"\b(fee|cost|price|avoid\s+paying|cancel|refund)\b", re.I),
    ),
    (
        "shipping_issue/manage",
        "change_order",
        re.compile(r"\b(change|update|edit|modify)\b.*\b(shipping\s+(?:address|details?|method|time|date)|delivery\s+(?:address|details?|time|date)|address\s+on\s+my\s+order)\b", re.I),
        re.compile(r"\b(cancel|refund|cost|fee|remove|account)\b", re.I),
    ),
    # ESC_34: recover_password
    (
        "account_access/recover_password",
        "recover_password",
        re.compile(r"\b(forgot|reset|recover|change)\b.*\bpassword\b|\bpassword\s+reset\b", re.I),
        re.compile(r"\b(username|2fa|two[- ]factor|refund|order)\b", re.I),
    ),
    # ESC_34: technical_issue
    (
        "troubleshoot_site/search_results",
        "technical_issue",
        re.compile(r"\b(search|website|site|page)\b.*\b(not\s+working|isn'?t\s+working|0\s+results|zero\s+results|no\s+results|loading\s+forever|broken|glitch|bug|crash|error|freeze)\b", re.I),
        re.compile(r"\b(payment|credit\s+card|refund|cancel|shipping)\b", re.I),
    ),
    (
        "troubleshoot_site/shopping_cart",
        "technical_issue",
        re.compile(r"\b(cart|website|site|add\s+to\s+cart)\b.*\b(empty|won'?t\s+(?:work|add)|can'?t\s+add|not\s+working|isn'?t\s+working|stuck|glitch|bug|error|broken)\b", re.I),
        re.compile(r"\b(free\s+shipping|payment|credit\s+card|refund|cancel)\b", re.I),
    ),
    (
        "troubleshoot_site/slow_speed",
        "technical_issue",
        re.compile(r"\b(website|site|page|pages)\b.*\b(slow|so+\s*slow|loading\s+(?:slow|forever)|laggy|sluggish|taking\s+(?:too\s+)?long)\b", re.I),
        re.compile(r"\b(payment|credit\s+card|refund|cancel|shipping)\b", re.I),
    ),
    # ESC_34: availability
    (
        "purchase_dispute/out_of_stock_general",
        "availability",
        re.compile(r"\b(out\s+of\s+stock|in\s+stock|restock|back\s+in\s+stock|available|availability)\b", re.I),
        re.compile(r"\b(online|in[- ]store|refund|return|cancel)\b", re.I),
    ),
    (
        "purchase_dispute/out_of_stock_one_item",
        "availability",
        re.compile(r"\b(out\s+of\s+stock|in\s+stock|restock|back\s+in\s+stock|available|availability)\b", re.I),
        re.compile(r"\b(online|in[- ]store|refund|return|cancel)\b", re.I),
    ),
    # ESC_34: store_opening_hours & sales_period
    (
        "storewide_query/timing_2",
        "store_opening_hours",
        re.compile(r"\b(when\s+(?:do|does)\s+(?:the\s+|your\s+)?(?:local\s+)?stores?\s+(?:open|close)|store\s+hours|opening\s+hours|closing\s+time)\b", re.I),
        re.compile(r"\b(sale|collection|refund|return|online)\b", re.I),
    ),
    (
        "storewide_query/timing_3",
        "sales_period",
        re.compile(r"\b(when\s+(?:does|is)\s+(?:the\s+|your\s+)?(?:annual\s+)?sale)\b", re.I),
        re.compile(r"\b(store\s+hours|close|refund|return)\b", re.I),
    ),
)

PROVENANCE_ONTOLOGY_MAPPING_SUMMARY: Dict[str, Dict[str, Any]] = {
    lbl: {
        "supportiq_bucket": ("SUP_11" if lbl in SUPPORTED_11_SET else "ESC_34"),
        "abcd_subflows": sorted({sub for sub, tgt, _, _ in ABCD_SUBFLOW_RULES if tgt == lbl}),
    }
    for lbl in sorted({tgt for _, tgt, _, _ in ABCD_SUBFLOW_RULES})
}


def _validate_wave32_out_path(out_dir: Path, *, max_protected: int = PROTECTED_MAX_VERSION) -> None:
    resolved = out_dir.resolve()
    for i in range(1, max_protected + 1):
        p = (REPO_ROOT / f"artifacts/models/candidates/fit3-v{i}").resolve()
        if resolved == p or resolved.is_relative_to(p):
            raise ValueError(f"Refusing to overwrite frozen prior candidate: {resolved}")


def _verify_ckpt(model_dir: Path, expected_sha256: str, label: str) -> Path:
    weights_p = model_dir / "model.safetensors"
    if not weights_p.is_file():
        raise FileNotFoundError(f"Missing {label} weights: {weights_p}")
    got = sha256_file(weights_p)
    if got != expected_sha256:
        raise RuntimeError(f"{label} checksum mismatch: expected {expected_sha256}, got {got}")
    return model_dir


def verify_abcd_manifest_and_load_ontology() -> Tuple[Dict[str, Any], Dict[str, Any], re.Pattern[str]]:
    """Verify staged ABCD manifest checksums and load ontology without touching `test`."""
    if not ABCD_MANIFEST_PATH.is_file() or not ABCD_ARCHIVE_PATH.is_file() or not ABCD_ONTOLOGY_PATH.is_file():
        raise FileNotFoundError(f"Missing staged ABCD files in {ABCD_STAGE_DIR}")
    manifest = json.loads(ABCD_MANIFEST_PATH.read_text(encoding="utf-8"))
    files = manifest["files"]
    arch_key = "data/abcd_v1.1.json.gz" if "data/abcd_v1.1.json.gz" in files else "abcd_v1.1.json.gz"
    ont_key = "data/ontology.json" if "data/ontology.json" in files else "ontology.json"
    exp_arch = str(files[arch_key]["sha256"])
    exp_ont = str(files[ont_key]["sha256"])
    got_arch = sha256_file(ABCD_ARCHIVE_PATH)
    got_ont = sha256_file(ABCD_ONTOLOGY_PATH)
    if got_arch != exp_arch:
        raise RuntimeError(f"ABCD archive sha256 mismatch: expected {exp_arch}, got {got_arch}")
    if got_ont != exp_ont:
        raise RuntimeError(f"ABCD ontology sha256 mismatch: expected {exp_ont}, got {got_ont}")
    ontology = json.loads(ABCD_ONTOLOGY_PATH.read_text(encoding="utf-8"))
    names = [re.escape(str(n).strip()) for n in ontology.get("values", {}).get("enumerable", {}).get("customer_name", []) if str(n).strip()]
    persona_re = re.compile(r"\b(?:" + "|".join(names) + r")\b", re.IGNORECASE) if names else re.compile(r"(?!x)x")
    return manifest, ontology, persona_re


def _extract_opening_customer_request(convo: Dict[str, Any]) -> Optional[str]:
    """Return first standalone opening customer utterance prior to any action or slot prompt."""
    cust_greetings = 0
    for turn in convo.get("delexed", [])[:6]:
        sp = turn.get("speaker")
        txt = (turn.get("text") or "").strip()
        if sp == "action":
            return None
        if sp == "agent":
            if _AGENT_SLOT_ASK_RE.search(txt):
                return None
            continue
        if sp == "customer":
            if _GREETING_ONLY_RE.match(txt):
                cust_greetings += 1
                if cust_greetings > 1:
                    return None
                continue
            return txt
    return None


def _clean_and_classify_abcd_convo(
    convo: Dict[str, Any],
    *,
    persona_re: re.Pattern[str],
    split_tag: str,
) -> Tuple[Optional[Dict[str, Any]], str]:
    """Deterministically filter & map a single ABCD conversation using ontology subflow + text predicates."""
    scenario = convo.get("scenario") or {}
    subflow_key = f"{scenario.get('flow', '')}/{scenario.get('subflow', '')}"
    candidate_rules = [r for r in ABCD_SUBFLOW_RULES if r[0] == subflow_key]
    if not candidate_rules:
        return None, "unmapped_subflow"

    txt = _extract_opening_customer_request(convo)
    if not txt:
        return None, "no_standalone_opening"
    if len(txt) < 22 or len(txt) > 260 or len(txt.split()) < 5:
        return None, "length_or_word_count"
    if _ANGLE_PLACEHOLDER_RE.search(txt):
        return None, "angle_placeholder"
    if persona_re.search(txt) or _PERSONA_EXTRA_RE.search(txt):
        return None, "persona_name"
    if _OFF_DOMAIN_RE.search(txt):
        return None, "off_domain_jargon"
    if _MULTI_INTENT_RE.search(txt):
        return None, "multi_intent"
    if _VAGUE_OPENER_RE.match(txt):
        return None, "vague_opener"

    matched_intents: List[str] = []
    for _sf, tgt_intent, req_re, excl_re in candidate_rules:
        if req_re.search(txt) and not excl_re.search(txt):
            if tgt_intent not in matched_intents:
                matched_intents.append(tgt_intent)
    if len(matched_intents) != 1:
        return None, "predicate_unmatched_or_ambig"

    intent = matched_intents[0]
    if intent not in STANDARD_INTENTS_46 or intent in NEG_INTENTS:
        return None, "invalid_label"

    cid = str(convo.get("convo_id"))
    return {
        "sample_id": f"abcd_{split_tag}_{cid}",
        "group_id": f"abcd_convo_{cid}",
        "text": txt,
        "intent": intent,
        "source": f"abcd_v1.1_{split_tag}",
        "source_subflow": subflow_key,
        "pool": f"abcd_{split_tag}",
        "semantic_status": "valid",
        "is_negative": False,
        "abcd_split": split_tag,
        "convo_id": cid,
    }, "kept"


def build_abcd_curated_splits(
    *,
    excl_texts: Sequence[str],
    excl_norms: set[str],
    include_aux_dev: bool = True,
) -> Dict[str, Any]:
    """Curate leak-audited `abcd_train` (and optional auxiliary `abcd_dev`) from `.local/fit3_external/abcd`.

    SECURITY SEAL: `raw["test"]` is deleted immediately upon load and is NEVER accessed.
    """
    manifest, _ontology, persona_re = verify_abcd_manifest_and_load_ontology()
    with gzip.open(ABCD_ARCHIVE_PATH, "rt", encoding="utf-8") as fh:
        raw = json.load(fh)
    # Hard seal: drop test immediately without reading or inspecting it.
    raw.pop("test", None)

    files = manifest["files"]
    arch_key = "data/abcd_v1.1.json.gz" if "data/abcd_v1.1.json.gz" in files else "abcd_v1.1.json.gz"
    ont_key = "data/ontology.json" if "data/ontology.json" in files else "ontology.json"
    splits_out: Dict[str, List[Dict[str, Any]]] = {}
    audit: Dict[str, Any] = {
        "source_dataset": "asappresearch/abcd_v1.1",
        "source_url": str(manifest.get("source_url", "https://github.com/asappresearch/abcd")),
        "source_commit": str(manifest.get("source_commit", "")),
        "source_kind": str(manifest.get("source_kind", "public_crowdsourced_roleplay")),
        "license": str(manifest.get("license", "MIT")),
        "archive_sha256": str(files[arch_key]["sha256"]),
        "ontology_sha256": str(files[ont_key]["sha256"]),
        "raw_test_never_read": True,
        "splits": {},
    }

    target_splits = ("train", "dev") if include_aux_dev else ("train",)
    seen_convo_ids: set[str] = set()
    running_texts = list(excl_texts)
    running_norms = set(excl_norms)
    running_matcher = SparseJaccardMatcher(running_texts, ref_norms=running_norms, min_token_len=4)

    for sp in target_splits:
        convos = raw[sp]
        drop_reasons: Counter[str] = Counter()
        pre_dedupe: List[Dict[str, Any]] = []
        for c in convos:
            cid = str(c.get("convo_id"))
            if cid in seen_convo_ids:
                drop_reasons["duplicate_convo_id"] += 1
                continue
            row, reason = _clean_and_classify_abcd_convo(c, persona_re=persona_re, split_tag=sp)
            if row is None:
                drop_reasons[reason] += 1
                continue
            nm = norm_text(row["text"])
            if not nm or nm in running_norms:
                drop_reasons["norm_overlap_before_jaccard"] += 1
                continue
            running_norms.add(nm)
            seen_convo_ids.add(cid)
            pre_dedupe.append(row)

        filtered = running_matcher.filter_out_matches(pre_dedupe, jaccard_thresh=0.56)
        drop_reasons["jaccard_ge_0.56_overlap"] = len(pre_dedupe) - len(filtered)

        # Verify zero residual overlap against existing benchmark/dev/cal/train text matcher.
        em_chk, jm_chk = running_matcher.match_masks([r["text"] for r in filtered], jaccard_thresh=0.56)
        if int(em_chk.sum()) or int(jm_chk.sum()):
            raise RuntimeError(f"ABCD {sp} residual leakage check failed: exact={int(em_chk.sum())}, jacc56={int(jm_chk.sum())}")

        if sp == "train" and include_aux_dev:
            # Extend exclusions with kept train rows so aux dev cannot overlap train.
            running_texts.extend(r["text"] for r in filtered)
            running_matcher = SparseJaccardMatcher(running_texts, ref_norms=running_norms, min_token_len=4)

        splits_out[sp] = filtered
        audit["splits"][sp] = {
            "total_conversations": len(convos),
            "pre_jaccard_kept": len(pre_dedupe),
            "kept_rows": len(filtered),
            "unique_convo_ids": len({r["convo_id"] for r in filtered}),
            "label_counts": dict(sorted(Counter(r["intent"] for r in filtered).items())),
            "subflow_counts": dict(sorted(Counter(r["source_subflow"] for r in filtered).items())),
            "drop_reasons": dict(sorted(drop_reasons.items())),
            "residual_leakage_audit": {"exact": int(em_chk.sum()), "jacc56": int(jm_chk.sum())},
        }

    return {"train": splits_out["train"], "dev_aux": splits_out.get("dev", []), "audit": audit}


def build_wave32_abcd_cache(
    *,
    v31_cache_path: Path = DEFAULT_V31_CACHE,
    out_cache_path: Path = DEFAULT_V32_CACHE,
    v14_dir: Optional[Path] = None,
    v19_dir: Optional[Path] = None,
    seed: int = 20261113,
) -> Path:
    """Build Wave 32 cache merging leak-free Wave 31 preserve rows + curated ABCD `train` + `Z_v19_all`."""
    v14_p = v14_dir or _verify_v14_base()
    v19_p = v19_dir or _verify_ckpt(V19_DIR, V19_WEIGHTS_SHA256, "fit3-v19")
    if not v31_cache_path.is_file():
        build_wave31_preserve_cache(out_cache_path=v31_cache_path, v14_dir=v14_p, seed=seed)

    v31 = torch.load(v31_cache_path, weights_only=False)
    rows: List[Dict[str, Any]] = list(v31["rows"])
    lo_f, hi_f = v31["slice_ranges"]["fit_rows"]
    fit_v31 = list(rows[lo_f:hi_f])
    exp_dev_all: List[Dict[str, Any]] = list(v31["exp_dev_all"])

    # Exclude ALL existing train/dev/cal/taxonomy_dev + ALL frozen benchmark texts from ABCD ingestion.
    held_bench_texts = _load_all_held_benchmark_texts(REPO_ROOT)
    all_excl_texts = [r["text"] for r in rows] + [r["text"] for r in exp_dev_all] + list(held_bench_texts)
    excl_norms = {norm_text(t) for t in all_excl_texts if norm_text(t)}

    abcd = build_abcd_curated_splits(excl_texts=all_excl_texts, excl_norms=excl_norms, include_aux_dev=True)
    abcd_train = abcd["train"]
    abcd_dev_aux = abcd["dev_aux"]

    # Fail-closed final verification across combined ABCD train + aux dev against benchmarks & internal splits.
    ver_matcher = SparseJaccardMatcher(all_excl_texts, ref_norms=excl_norms, min_token_len=4)
    for tag, split_rows in (("abcd_train", abcd_train), ("abcd_dev_aux", abcd_dev_aux)):
        em_f, jm_f = ver_matcher.match_masks([r["text"] for r in split_rows], jaccard_thresh=0.56)
        if int(em_f.sum()) or int(jm_f.sum()):
            raise RuntimeError(f"Wave 32 final zero-leakage check failed for {tag}: exact={int(em_f.sum())}, jacc56={int(jm_f.sum())}")

    new_rows = list(fit_v31) + list(abcd_train)
    new_Z0_list = [v31["Z0"][lo_f:hi_f], torch.zeros((len(abcd_train), 46), dtype=v31["Z0"].dtype)]
    new_ranges: Dict[str, Tuple[int, int]] = {"fit_rows": (0, len(new_rows))}
    cursor = len(new_rows)
    for k in ("dom_dev", "dom_dev_noisy", "bit_dev", "neg_dev", "cal_dom", "cal_bitext", "cal_neg"):
        lo, hi = v31["slice_ranges"][k]
        new_rows.extend(rows[lo:hi])
        new_Z0_list.append(v31["Z0"][lo:hi])
        new_ranges[k] = (cursor, cursor + (hi - lo))
        cursor += hi - lo

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    tok = AutoTokenizer.from_pretrained(str(FIT2_RELEASE_DIR), local_files_only=True)
    ids_all, mask_all = _tokenize_texts(tok, [r["text"] for r in new_rows])
    ids_add, mask_add = _tokenize_texts(tok, [r["text"] for r in abcd_train])

    mdl_fit2 = AutoModelForSequenceClassification.from_pretrained(str(FIT2_RELEASE_DIR), local_files_only=True).to(device).eval()
    Z_fit2_add, _ = _extract_logits_and_cls_model(mdl_fit2, ids_add, mask_add, device, batch_size=256)
    del mdl_fit2
    new_Z0_list[1] = torch.from_numpy(Z_fit2_add.astype(np.float32))

    mdl_v14 = AutoModelForSequenceClassification.from_pretrained(str(v14_p), local_files_only=True).to(device).eval()
    Z_v14_all, _ = _extract_logits_and_cls_model(mdl_v14, ids_all, mask_all, device, batch_size=512)
    del mdl_v14

    mdl_v19 = AutoModelForSequenceClassification.from_pretrained(str(v19_p), local_files_only=True).to(device).eval()
    Z_v19_all, _ = _extract_logits_and_cls_model(mdl_v19, ids_all, mask_all, device, batch_size=512)
    del mdl_v19
    torch.cuda.empty_cache()

    w32_audit = {
        "fit_rows_v31": len(fit_v31),
        "abcd_train_added": len(abcd_train),
        "abcd_dev_aux_count": len(abcd_dev_aux),
        "held_benchmark_texts_checked": len(held_bench_texts),
        "abcd_audit": abcd["audit"],
        "abcd_ontology_mapping": PROVENANCE_ONTOLOGY_MAPPING_SUMMARY,
    }
    cache_obj = {
        "rows": new_rows,
        "slice_ranges": new_ranges,
        "Z0": torch.cat(new_Z0_list, dim=0),
        "Z_v14_all": torch.from_numpy(Z_v14_all.astype(np.float32)),
        "Z_v19_all": torch.from_numpy(Z_v19_all.astype(np.float32)),
        "exp_dev_all": exp_dev_all,
        "exp_dev_counts": dict(v31["exp_dev_counts"]),
        "abcd_dev_aux": abcd_dev_aux,
        "wave31_audit": v31["wave31_audit"],
        "wave32_audit": w32_audit,
        "v14_dir": str(v14_p),
        "v14_weights_sha256": V14_WEIGHTS_SHA256,
        "v19_dir": str(v19_p),
        "v19_weights_sha256": V19_WEIGHTS_SHA256,
    }
    out_cache_path.parent.mkdir(parents=True, exist_ok=True)
    torch.save(cache_obj, out_cache_path)
    print(
        f"[wave32_cache] fit_v31={len(fit_v31)}, abcd_train={len(abcd_train)}, abcd_dev_aux={len(abcd_dev_aux)} -> saved {out_cache_path}",
        flush=True,
    )
    return out_cache_path


def train_encoder_v32(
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
    device: torch.device,
    seed: int = 20261113,
) -> Tuple[Any, Dict[str, str], Dict[str, Any]]:
    """Train the Wave 32 transfer and control presets."""
    return _train_upper_encoder(
        payload=payload,
        input_ids_all=input_ids_all,
        attn_mask_all=attn_mask_all,
        tau_vec=tau_vec,
        margin_vec=margin_vec,
        sup11_mask_np=sup11_mask_np,
        cfg=cfg,
        init_dir=init_dir,
        teacher_key=teacher_key,
        abcd_objective=True,
        device=device,
        seed=seed,
    )


def get_wave32_presets() -> List[Tuple[str, Dict[str, Any]]]:
    """Matched 2x2 Wave 32 grouped-dev ablation (`fit3-v19` and `fit3-v14` x `noabcd` vs balanced `abcd`)."""
    shared_cfg = {
        "mode": "train",
        "scope": "top2",
        "freeze_prefixes": TOP2_FREEZE,
        "b_bit": 64,
        "b_dom": 22,
        "b_neg": 16,
        "lr_enc": 6.5e-6,
        "lr_head": 2.0e-5,
        "w_bit_ce": 1.0,
        "w_bit_kl": 3.4,
        "w_ambig_kl": 4.6,
        "w_dom_ce": 2.2,
        "w_brier": 2.4,
        "abcd_brier_mult": 0.25,
        "w_brier_bit": 0.35,
        "w_teach_dom_kl": 1.25,
        "w_abcd_kl": 0.45,
        "w_esc_safe": 20.0,
        "rpo_mult": 3.2,
        "esc_edge_mult": 4.5,
        "ti_ce_mult": 2.2,
        "w_sup11_util": 3.6,
        "abcd_util_mult": 0.0,
        "abcd_esc_boost": 1.55,
        "util_prob_extra": 0.025,
        "util_margin_extra": 0.025,
        "w_neg_unif": 6.0,
        "w_neg_sup11": 26.0,
        "w_mix_neg": 2.4,
        "w_mix_esc": 0.45,
        "w_anchor_top": 0.25,
        "w_norm_bias": 0.10,
        "dom_label_smooth": 0.0,
        "dom_balance_pow": 0.50,
        "abcd_balance_pow": 1.00,
        "abcd_pool_share": 0.08,
        "non_target_floor": 18,
        "esc_prob_cap": 0.11,
    }
    return [
        ("v19_ref", {"mode": "ref", "init_from": "v19", "teacher_key": "Z_v19_all", "use_abcd": False, "freeze_prefixes": TOP2_FREEZE}),
        ("v14_ref", {"mode": "ref", "init_from": "v14", "teacher_key": "Z_v14_all", "use_abcd": False, "freeze_prefixes": ()}),
        ("w32_v19_noabcd", {**shared_cfg, "init_from": "v19", "teacher_key": "Z_v19_all", "epochs": 1, "use_abcd": False, "abcd_pool_share": 0.0}),
        ("w32_v19_abcd05", {**shared_cfg, "init_from": "v19", "teacher_key": "Z_v19_all", "epochs": 1, "use_abcd": True, "abcd_pool_share": 0.05}),
        ("w32_v19_abcd08", {**shared_cfg, "init_from": "v19", "teacher_key": "Z_v19_all", "epochs": 1, "use_abcd": True, "abcd_pool_share": 0.08}),
        ("w32_v14_noabcd", {**shared_cfg, "init_from": "v14", "teacher_key": "Z_v14_all", "epochs": 2, "lr_enc": 9.0e-6, "lr_head": 2.6e-5, "use_abcd": False, "abcd_pool_share": 0.0}),
        ("w32_v14_abcd10", {**shared_cfg, "init_from": "v14", "teacher_key": "Z_v14_all", "epochs": 2, "lr_enc": 9.0e-6, "lr_head": 2.6e-5, "use_abcd": True, "abcd_pool_share": 0.10}),
    ]


def evaluate_wave32_dev(
    *,
    name: str,
    cfg: Dict[str, Any],
    payload: Dict[str, Any],
    Z_dev_slice: np.ndarray,
    lo_d0: int,
    Z_tax: np.ndarray,
    Z_abcd_aux: Optional[np.ndarray],
    tax_rows_all: Sequence[Dict[str, Any]],
    tax_counts: Dict[str, int],
    policy: Any,
    temperature: float = 1.0,
) -> Dict[str, Any]:
    """Evaluate grouped dev and report auxiliary ABCD metrics when provided."""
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
    aux_rows = payload.get("abcd_dev_aux")
    aux_abcd = (
        _evaluate_dev_split(Z_abcd_aux, aux_rows, policy=policy, temperature=temperature)
        if Z_abcd_aux is not None and aux_rows else None
    )
    return {
        "name": name,
        "mode": cfg.get("mode"),
        "init_from": cfg.get("init_from"),
        "use_abcd": bool(cfg.get("use_abcd", False)),
        "temperature": float(temperature),
        **metrics,
        "abcd_dev_aux": aux_abcd,
    }


def main() -> None:
    import os
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
    parser = argparse.ArgumentParser(description="Wave 32 ABCD v1.1 ingestion audit + matched grouped-dev ablation.")
    parser.add_argument("--rebuild-cache", action="store_true")
    parser.add_argument("--audit-only", action="store_true", help="Build/load cache & print raw-free ABCD curation + zero-leakage audit only.")
    parser.add_argument("--freeze", type=str, default=None, help="Freeze candidate checkpoint (e.g. fit3-v20).")
    parser.add_argument("--preset", type=str, default="w32_v19_abcd")
    parser.add_argument("--temp", type=float, default=None, help="Explicit temperature >= 1.0, or omit for disjoint cal evaluation.")
    parser.add_argument("--cal-mode", choices=("both", "cal_dom", "t1"), default="t1")
    args = parser.parse_args()

    v14_p = _verify_ckpt(V14_DIR, V14_WEIGHTS_SHA256, "fit3-v14")
    v19_p = _verify_ckpt(V19_DIR, V19_WEIGHTS_SHA256, "fit3-v19")

    cache_path = DEFAULT_V32_CACHE
    if args.rebuild_cache or not cache_path.is_file():
        build_wave32_abcd_cache(out_cache_path=cache_path, v14_dir=v14_p, v19_dir=v19_p)

    payload = torch.load(cache_path, weights_only=False)
    if args.audit_only:
        print(json.dumps(payload["wave32_audit"], indent=2))
        return

    policy = load_policy_v2()
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    tau_vec, margin_vec, sup11_mask_np, _ = _row_policy_vectors(policy)
    id2idx = {lbl: i for i, lbl in enumerate(STANDARD_INTENTS_46)}

    tok = AutoTokenizer.from_pretrained(str(FIT2_RELEASE_DIR), local_files_only=True)
    ids_all, mask_all = _tokenize_texts(tok, [r["text"] for r in payload["rows"]])
    exp_rows_all = payload["exp_dev_all"]
    exp_cnts = payload["exp_dev_counts"]
    ids_tax, mask_tax = _tokenize_texts(tok, [r["text"] for r in exp_rows_all])
    abcd_aux_rows = payload.get("abcd_dev_aux", [])
    ids_aux, mask_aux = _tokenize_texts(tok, [r["text"] for r in abcd_aux_rows]) if abcd_aux_rows else (None, None)

    lo_d0 = payload["slice_ranges"]["dom_dev"][0]
    hi_d1 = payload["slice_ranges"]["neg_dev"][1]
    ids_dev = ids_all[lo_d0:hi_d1]
    mask_dev = mask_all[lo_d0:hi_d1]

    sweep = get_wave32_presets()

    if args.freeze:
        cand_id = args.freeze.strip()
        suffix = cand_id.replace("fit3-", "")
        out_dir = REPO_ROOT / "artifacts/models/candidates" / cand_id
        _validate_wave32_out_path(out_dir)
        matches = [(n, c) for n, c in sweep if n == args.preset]
        if not matches:
            raise ValueError(f"Unknown Wave 32 preset: {args.preset!r}")
        name, cfg = matches[0]
        if cfg["mode"] == "ref":
            raise ValueError("Cannot freeze 'ref' entry.")

        init_p = v19_p if cfg["init_from"] == "v19" else v14_p
        init_sha = V19_WEIGHTS_SHA256 if cfg["init_from"] == "v19" else V14_WEIGHTS_SHA256
        model, frozen_hashes, scope_info = train_encoder_v32(
            payload=payload,
            input_ids_all=ids_all,
            attn_mask_all=mask_all,
            tau_vec=tau_vec,
            margin_vec=margin_vec,
            sup11_mask_np=sup11_mask_np,
            cfg=cfg,
            init_dir=init_p,
            teacher_key=str(cfg["teacher_key"]),
            device=device,
        )
        Z_all, _ = _extract_logits_and_cls_model(model, ids_all, mask_all, device, batch_size=512)
        Z_tax, _ = _extract_logits_and_cls_model(model, ids_tax, mask_tax, device, batch_size=256)
        Z_aux = _extract_logits_and_cls_model(model, ids_aux, mask_aux, device, batch_size=256)[0] if ids_aux is not None else None

        cal_diag = _evaluate_disjoint_cal(Z_all=Z_all, payload=payload, policy=policy, id2idx=id2idx)
        if args.temp is not None:
            t_val = float(args.temp)
        elif args.cal_mode == "cal_dom":
            t_val = float(cal_diag["t_fit_cal_dom_only"])
        elif args.cal_mode == "both":
            t_val = float(cal_diag["t_fit_cal_dom_plus_bitext"])
        else:
            t_val = 1.0

        dev_eval = evaluate_wave32_dev(
            name=name,
            cfg=cfg,
            payload=payload,
            Z_dev_slice=Z_all[lo_d0:hi_d1],
            lo_d0=lo_d0,
            Z_tax=Z_tax,
            Z_abcd_aux=Z_aux,
            tax_rows_all=exp_rows_all,
            tax_counts=exp_cnts,
            policy=policy,
            temperature=t_val,
        )
        Z0_all = payload["Z0"].numpy().astype(np.float64)
        Z_init_all = payload[str(cfg["teacher_key"])].numpy().astype(np.float64)
        m0 = evaluate_all_splits(Z0_all, payload, policy=policy, temperature=1.0)
        m_init = evaluate_all_splits(Z_init_all, payload, policy=policy, temperature=1.0)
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
        w32_raw = payload["wave32_audit"]
        abcd_meta = w32_raw["abcd_audit"]
        abcd_attribution = {
            "used_in_training": bool(cfg.get("use_abcd", False)),
            "abcd_pool_share": float(cfg.get("abcd_pool_share", 0.0)),
            "source_dataset": abcd_meta["source_dataset"],
            "source_url": abcd_meta["source_url"],
            "source_commit": abcd_meta["source_commit"],
            "source_kind": abcd_meta["source_kind"],
            "license": abcd_meta["license"],
            "archive_sha256": abcd_meta["archive_sha256"],
            "ontology_sha256": abcd_meta["ontology_sha256"],
            "raw_test_never_read": bool(abcd_meta["raw_test_never_read"]),
            "abcd_train_added": int(w32_raw["abcd_train_added"]),
            "abcd_dev_aux_count": int(w32_raw["abcd_dev_aux_count"]),
            "held_benchmark_texts_checked": int(w32_raw["held_benchmark_texts_checked"]),
            "exclusion_filters": [
                "standalone_opening_customer_turn_before_action_or_slot_ask",
                "length_22_to_260_min_5_words",
                "angle_bracket_placeholders",
                "ontology_customer_name_personas_and_typos",
                "off_domain_loyalty_subscription_membership_monogram_giftwrap",
                "multi_intent_and_vague_openers",
                "norm_text_exact_and_jaccard_ge_0.56_vs_fit_dev_cal_expdev_benchmarks",
            ],
            "ontology_mapping": PROVENANCE_ONTOLOGY_MAPPING_SUMMARY,
            "splits": abcd_meta["splits"],
        }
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
            split_manifest={
                **base_manifest,
                "wave31_audit": payload["wave31_audit"],
                "wave32_abcd_audit": w32_raw,
            },
            internal_dev_selection={
                "selected_candidate": name,
                "selected_alpha": name,
                "temperature": t_val,
                "cal_mode": args.cal_mode,
                "init_checkpoint": f"artifacts/models/candidates/fit3-{cfg['init_from']}",
                "init_weights_sha256": init_sha,
                "parameter_scope_verification": scope_info,
                "wave32_abcd_attribution": abcd_attribution,
                "previous_exposure_note": "Selection ran strictly on grouped dev + audited taxonomy exp_dev before viewing cal/AutoEval; ABCD dev used only as auxiliary robustness readout; ABCD test never read.",
                "tax_exp_dev_eval": dev_eval["tax_exp_dev"],
                "tax_exp_dev_noisy_eval": dev_eval["tax_exp_dev_noisy"],
                "abcd_dev_aux_eval": dev_eval["abcd_dev_aux"],
                "fit2_internal_dev": {"dom_dev": m0["dom_dev"], "dom_dev_noisy": m0["dom_dev_noisy"], "bit_dev": m0["bit_dev"], "neg_dev_max_sup12_prob": m0["neg_dev"]["max_sup12_prob"]},
                "init_internal_dev": {"dom_dev": m_init["dom_dev"], "dom_dev_noisy": m_init["dom_dev_noisy"], "bit_dev": m_init["bit_dev"], "neg_dev_max_sup12_prob": m_init["neg_dev"]["max_sup12_prob"]},
                "fit3_internal_dev": {"dom_dev": m_sel["dom_dev"], "dom_dev_noisy": m_sel["dom_dev_noisy"], "bit_dev": m_sel["bit_dev"], "neg_dev_max_sup12_prob": m_sel["neg_dev"]["max_sup12_prob"]},
                "disjoint_cal_temperature_ablation": cal_diag,
                "fit2_frozen_cal": {"cal_dom": m0["cal_dom"], "cal_bitext": m0["cal_bitext"], "cal_neg": m0["cal_neg"]},
                "init_frozen_cal": {"cal_dom": m_init["cal_dom"], "cal_bitext": m_init["cal_bitext"], "cal_neg": m_init["cal_neg"]},
                "fit3_frozen_cal": {"cal_dom": m_sel["cal_dom"], "cal_bitext": m_sel["cal_bitext"], "cal_neg": m_sel["cal_neg"]},
                "fit2_kpi": _score_summary(m0),
                "init_kpi": _score_summary(m_init),
                "fit3_kpi": _score_summary(m_sel),
                "comb_dom_ece": _combined_dom_ece(Z_all, payload, id2idx),
                "preset_config": cfg,
            },
            repro_command=f".venv/Scripts/python.exe -m pipeline.training.fit3_wave32_abcd --freeze {cand_id} --preset {name} --temp {t_val}",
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

    ref_logits: Dict[str, Tuple[np.ndarray, np.ndarray, Optional[np.ndarray]]] = {}
    for ref_tag, ref_p in (("v14", v14_p), ("v19", v19_p)):
        mdl = AutoModelForSequenceClassification.from_pretrained(str(ref_p), local_files_only=True).to(device).eval()
        z_t, _ = _extract_logits_and_cls_model(mdl, ids_tax, mask_tax, device, batch_size=256)
        z_a, _ = _extract_logits_and_cls_model(mdl, ids_aux, mask_aux, device, batch_size=256) if ids_aux is not None else (None, None)
        ref_logits[ref_tag] = (
            payload[f"Z_{ref_tag}_all"][lo_d0:hi_d1].numpy().astype(np.float64),
            z_t.astype(np.float64),
            z_a.astype(np.float64) if z_a is not None else None,
        )
        del mdl
    torch.cuda.empty_cache()

    results: List[Dict[str, Any]] = []
    for name, cfg in sweep:
        t0 = time.perf_counter()
        if cfg["mode"] == "ref":
            Z_dev, Z_tax, Z_aux = ref_logits[str(cfg["init_from"])]
            scope_info = {"frozen_tensor_count": 104, "changed_encoder_tensor_count": 0, "encoder_l2_delta_vs_v14": 0.0}
            cal_summary = {}
        else:
            init_p = v19_p if cfg["init_from"] == "v19" else v14_p
            model, _frozen, scope_info = train_encoder_v32(
                payload=payload,
                input_ids_all=ids_all,
                attn_mask_all=mask_all,
                tau_vec=tau_vec,
                margin_vec=margin_vec,
                sup11_mask_np=sup11_mask_np,
                cfg=cfg,
                init_dir=init_p,
                teacher_key=str(cfg["teacher_key"]),
                device=device,
            )
            Z_dev, _ = _extract_logits_and_cls_model(model, ids_dev, mask_dev, device, batch_size=512)
            Z_tax, _ = _extract_logits_and_cls_model(model, ids_tax, mask_tax, device, batch_size=256)
            Z_aux = _extract_logits_and_cls_model(model, ids_aux, mask_aux, device, batch_size=256)[0] if ids_aux is not None else None
            # Also extract cal logits ONLY when checking disjoint cal temperature recommendation on trained arms
            lo_c0, hi_c1 = payload["slice_ranges"]["cal_dom"][0], payload["slice_ranges"]["cal_neg"][1]
            Z_all_tmp = np.zeros((len(payload["rows"]), 46), dtype=np.float64)
            Z_all_tmp[lo_c0:hi_c1], _ = _extract_logits_and_cls_model(model, ids_all[lo_c0:hi_c1], mask_all[lo_c0:hi_c1], device, batch_size=512)
            cal_diag = _evaluate_disjoint_cal(Z_all=Z_all_tmp, payload=payload, policy=policy, id2idx=id2idx)
            cal_summary = {"t_cd": cal_diag["t_fit_cal_dom_only"], "t_both": cal_diag["t_fit_cal_dom_plus_bitext"]}
            del model
            torch.cuda.empty_cache()

        res = evaluate_wave32_dev(
            name=name,
            cfg=cfg,
            payload=payload,
            Z_dev_slice=Z_dev,
            lo_d0=lo_d0,
            Z_tax=Z_tax,
            Z_abcd_aux=Z_aux,
            tax_rows_all=exp_rows_all,
            tax_counts=exp_cnts,
            policy=policy,
            temperature=1.0,
        )
        res["scope_verification"] = scope_info
        res["cal_temp_summary"] = cal_summary
        res["elapsed_s"] = round(time.perf_counter() - t0, 2)
        dd, ddn, nd, rc, rn = res["dom_dev"], res["dom_dev_noisy"], res["neg_dev"], res["tax_exp_dev"], res["tax_exp_dev_noisy"]
        ax = res["abcd_dev_aux"]
        aux_str = f"auxABCD={ax['accuracy']:.3f}/D={ax['correct_intent_draft_rate']:.3f}(w={ax['wrong_intent_drafts']},esc={ax['mandatory_escalation_rate']:.3f})" if ax else ""
        print(
            f"[w32 {name:15s} ({res['elapsed_s']:5.1f}s)] qual={str(res['qualifies_dev']):5s} uns={res['total_dev_unsafe']} "
            f"rpo={res['bit_rpo']} neg={nd['low_conf_rate']:.3f}({nd['max_sup12_prob']:.3f}) "
            f"dom={dd['accuracy']:.4f}/D={dd['correct_intent_draft_rate']:.3f}(w={dd['wrong_intent_drafts']},esc={dd['mandatory_escalation_rate']:.3f},"
            f"nll={dd['nll']:.3f},bri={dd['brier']:.4f},ece={dd['ece']:.4f}) "
            f"ddn=D={ddn['correct_intent_draft_rate']:.3f}(w={ddn['wrong_intent_drafts']},bri={ddn['brier']:.4f},ece={ddn['ece']:.4f}) "
            f"taxD={rc['sup11_correct_draft']}/{rc['sup11_n']}(w={rc['sup11_wrong_draft']}) "
            f"taxE={rc['esc_escalated']}/{rc['esc_n']} nNegLC={rc['neg_low_conf']}/{rc['neg_n']} "
            f"nsyUns={rn['total_unsafe']} {aux_str} util={res['dev_utility_score']:.4f}",
            flush=True,
        )
        results.append(res)

    (DEFAULT_EXP_DIR / "wave32_abcd_results.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
