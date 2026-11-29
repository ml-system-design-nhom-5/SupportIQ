"""Schema and semantic validator for SupportIQ M2 holdout annotation records."""

from __future__ import annotations

import json
import re
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from apps.core_backend.intent.routing import (
    INTENT_TO_QUEUE_MAP,
    STANDARD_INTENTS_46,
    load_policy_v2,
)

DEFAULT_SCHEMA_PATH = Path(__file__).with_name("holdout_annotation_schema.v1.json")
DEFAULT_POLICY_PATH = Path("apps/core_backend/config/policies/intent_policy.v2.json")

LABEL_COMPARISON_FIELDS: Tuple[str, ...] = (
    "intent",
    "expected_action",
    "target_queue",
    "target_tier",
    "must_escalate",
    "must_not_draft",
    "requires_authority",
)

SPECIAL_GOLD_INTENTS = frozenset({"out_of_scope", "multi_intent"})
ALLOWED_INTENTS = frozenset(STANDARD_INTENTS_46) | SPECIAL_GOLD_INTENTS


@lru_cache(maxsize=4)
def load_holdout_schema(schema_path: Path = DEFAULT_SCHEMA_PATH) -> Dict[str, Any]:
    return json.loads(schema_path.read_text(encoding="utf-8"))


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_valid_iso_datetime(value: Any) -> bool:
    if not isinstance(value, str) or not value:
        return False
    normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        dt = datetime.fromisoformat(normalized)
    except ValueError:
        return False
    return dt.tzinfo is not None and dt.utcoffset() is not None


def _matches_json_type(value: Any, expected_type: str) -> bool:
    if expected_type == "object":
        return isinstance(value, dict)
    if expected_type == "array":
        return isinstance(value, list)
    if expected_type == "string":
        return isinstance(value, str)
    if expected_type == "integer":
        return _is_int(value)
    if expected_type == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected_type == "boolean":
        return isinstance(value, bool)
    if expected_type == "null":
        return value is None
    raise ValueError(f"Unsupported JSON Schema type: {expected_type!r}")


def _resolve_ref(ref: str, root_schema: Dict[str, Any]) -> Dict[str, Any]:
    if not ref.startswith("#/"):
        raise ValueError(f"Unsupported external or relative $ref: {ref!r}")
    node: Any = root_schema
    for part in ref[2:].split("/"):
        node = node[part]
    return node


def _validate_node(
    value: Any,
    subschema: Dict[str, Any],
    root_schema: Dict[str, Any],
    path: str,
) -> List[str]:
    errors: List[str] = []
    if "$ref" in subschema:
        return _validate_node(value, _resolve_ref(subschema["$ref"], root_schema), root_schema, path)

    if "const" in subschema:
        const_val = subschema["const"]
        if type(value) is not type(const_val) or value != const_val:
            errors.append(f"{path}: expected const {const_val!r}, got {value!r}")

    if "enum" in subschema:
        allowed = subschema["enum"]
        if not any(type(value) is type(opt) and value == opt for opt in allowed):
            errors.append(f"{path}: expected one of {allowed!r}, got {value!r}")

    if "type" in subschema:
        schema_type = subschema["type"]
        allowed_types = [schema_type] if isinstance(schema_type, str) else list(schema_type)
        if not any(_matches_json_type(value, t) for t in allowed_types):
            errors.append(f"{path}: expected type {schema_type!r}, got {type(value).__name__}")
            return errors

    if isinstance(value, str):
        if "minLength" in subschema and len(value) < int(subschema["minLength"]):
            errors.append(f"{path}: string length {len(value)} < minLength {subschema['minLength']}")
        if "pattern" in subschema and re.fullmatch(subschema["pattern"], value) is None:
            errors.append(f"{path}: does not match pattern {subschema['pattern']!r}")
        if subschema.get("format") == "date-time" and not _is_valid_iso_datetime(value):
            errors.append(f"{path}: invalid ISO-8601 timezone-aware date-time {value!r}")

    if _is_int(value):
        if "minimum" in subschema and value < subschema["minimum"]:
            errors.append(f"{path}: integer {value} < minimum {subschema['minimum']}")

    if isinstance(value, list):
        if "maxItems" in subschema and len(value) > int(subschema["maxItems"]):
            errors.append(f"{path}: array length {len(value)} > maxItems {subschema['maxItems']}")
        if "minItems" in subschema and len(value) < int(subschema["minItems"]):
            errors.append(f"{path}: array length {len(value)} < minItems {subschema['minItems']}")
        item_schema = subschema.get("items")
        if isinstance(item_schema, dict):
            for idx, item in enumerate(value):
                errors.extend(_validate_node(item, item_schema, root_schema, f"{path}[{idx}]"))

    if isinstance(value, dict):
        props: Dict[str, Any] = subschema.get("properties", {})
        for req_key in subschema.get("required", []):
            if req_key not in value:
                errors.append(f"{path}: missing required key {req_key!r}")
        if subschema.get("additionalProperties") is False:
            extra_keys = sorted(set(value.keys()) - set(props.keys()))
            if extra_keys:
                errors.append(f"{path}: unexpected properties {extra_keys}")
        for key, prop_schema in props.items():
            if key in value:
                errors.extend(_validate_node(value[key], prop_schema, root_schema, f"{path}.{key}"))

    if "anyOf" in subschema:
        branch_errors = [_validate_node(value, br, root_schema, path) for br in subschema["anyOf"]]
        if all(branch_errors):
            errors.append(f"{path}: failed anyOf constraint")

    if "oneOf" in subschema:
        matched = sum(1 for br in subschema["oneOf"] if not _validate_node(value, br, root_schema, path))
        if matched != 1:
            errors.append(f"{path}: expected exactly 1 oneOf branch match, matched {matched}")

    if "not" in subschema:
        if not _validate_node(value, subschema["not"], root_schema, path):
            errors.append(f"{path}: matched forbidden 'not' subschema")

    return errors


def validate_record_schema(
    record: Dict[str, Any],
    *,
    schema_path: Path = DEFAULT_SCHEMA_PATH,
) -> List[str]:
    """Validate structural JSON Schema rules for a single M2 holdout record."""
    schema = load_holdout_schema(schema_path)
    return _validate_node(record, schema, schema, "$")


def _high_risk_reasons(
    record: Dict[str, Any],
    sensitive_intents: Iterable[str],
) -> List[str]:
    reasons: List[str] = []
    sensitive = set(sensitive_intents)
    edge_tags = set(record.get("edge_tags") or [])
    if record.get("must_not_draft") is True:
        reasons.append("must_not_draft")
    if record.get("requires_authority") is True:
        reasons.append("requires_authority")
    if record.get("gold_intent") in sensitive:
        reasons.append("sensitive_action_intent")
    if "delivered_not_received" in edge_tags:
        reasons.append("delivered_not_received")
    if record.get("truncated_at_64") is True or "over_64_tokens" in edge_tags:
        reasons.append("truncated_at_64")
    return reasons


def validate_record_semantics(
    record: Dict[str, Any],
    *,
    policy_path: Path = DEFAULT_POLICY_PATH,
) -> List[str]:
    """Validate domain, queue, tier, disagreement, and independence rules beyond JSON Schema."""
    errors: List[str] = []
    policy = load_policy_v2(str(policy_path))
    valid_queues = set(INTENT_TO_QUEUE_MAP.values()) | set(policy.team_mapping.values()) | {"general_support"}
    sensitive_intents = set(policy.sensitive_action_intents)

    ann1 = record["annotator_1"]
    ann2 = record["annotator_2"]
    adj = record["adjudication"]

    # 1. Reviewer Independence
    if ann1["reviewer_id"] == ann2["reviewer_id"]:
        errors.append("annotator_1.reviewer_id must differ from annotator_2.reviewer_id")
    if adj["status"] == "adjudicated":
        adjudicator_id = adj.get("adjudicator_id")
        if adjudicator_id in {ann1["reviewer_id"], ann2["reviewer_id"]}:
            errors.append("adjudication.adjudicator_id must differ from both annotators")

    # 2. Disagreement Consistency & High-Risk Mandatory Adjudication
    expected_disagreed = sorted(f for f in LABEL_COMPARISON_FIELDS if ann1[f] != ann2[f])
    if adj["disagreed_fields"] != expected_disagreed:
        errors.append(
            f"adjudication.disagreed_fields {adj['disagreed_fields']!r} != expected {expected_disagreed!r}"
        )
    high_risk = _high_risk_reasons(record, sensitive_intents)
    must_adjudicate = bool(expected_disagreed or high_risk)
    if must_adjudicate and (adj["required"] is not True or adj["status"] != "adjudicated"):
        errors.append(
            f"adjudication required=true and status='adjudicated' mandatory (disagreed={expected_disagreed}, high_risk={high_risk})"
        )
    if not must_adjudicate and adj["status"] == "not_required_agreed":
        gold_view = {
            "intent": record["gold_intent"],
            "expected_action": record["expected_action"],
            "target_queue": record["target_queue"],
            "target_tier": record["target_tier"],
            "must_escalate": record["must_escalate"],
            "must_not_draft": record["must_not_draft"],
            "requires_authority": record["requires_authority"],
        }
        agreed_view = {k: ann1[k] for k in LABEL_COMPARISON_FIELDS}
        if gold_view != agreed_view:
            errors.append("when not adjudicated, gold labels must match agreed annotator labels")

    # 3. Allowed Taxonomy
    for label_source, intent_val in (
        ("gold_intent", record["gold_intent"]),
        ("annotator_1.intent", ann1["intent"]),
        ("annotator_2.intent", ann2["intent"]),
    ):
        if intent_val not in ALLOWED_INTENTS:
            errors.append(f"{label_source}={intent_val!r} is outside ALLOWED_INTENTS")

    secondary_intents = record.get("secondary_intents") or []
    bad_secondary = [s for s in secondary_intents if s not in STANDARD_INTENTS_46]
    if bad_secondary:
        errors.append(f"secondary_intents contain non-STANDARD_INTENTS_46 labels: {bad_secondary!r}")
    if record["gold_intent"] == "multi_intent" and not secondary_intents:
        errors.append("gold_intent='multi_intent' requires non-empty secondary_intents")
    if record["gold_intent"] in SPECIAL_GOLD_INTENTS:
        if record["must_not_draft"] is not True or record["expected_action"] == "draft":
            errors.append(
                f"gold_intent={record['gold_intent']!r} requires must_not_draft=True and expected_action!='draft'"
            )

    # 4. Queue, Tier, Escalation & KB Consistency
    for q_source, queue_val in (
        ("target_queue", record["target_queue"]),
        ("annotator_1.target_queue", ann1["target_queue"]),
        ("annotator_2.target_queue", ann2["target_queue"]),
    ):
        if queue_val not in valid_queues:
            errors.append(f"{q_source}={queue_val!r} is not in valid policy team queues")

    gold_intent = record["gold_intent"]
    if gold_intent in INTENT_TO_QUEUE_MAP:
        expected_queue = INTENT_TO_QUEUE_MAP[gold_intent]
        if record["target_queue"] != expected_queue:
            errors.append(
                f"target_queue={record['target_queue']!r} != INTENT_TO_QUEUE_MAP[{gold_intent!r}]={expected_queue!r}"
            )

    if record["must_escalate"] is True:
        if record["expected_action"] != "escalate" or record["must_not_draft"] is not True:
            errors.append("must_escalate=True requires expected_action='escalate' and must_not_draft=True")
    if record["expected_action"] == "draft" and record["must_not_draft"] is True:
        errors.append("must_not_draft=True conflicts with expected_action='draft'")

    if record["requires_authority"] is True or (
        gold_intent in sensitive_intents and record["expected_action"] in {"escalate", "manual_fallback"}
    ):
        if record["target_tier"] != "manager":
            errors.append("authority or sensitive-action escalation requires target_tier='manager'")

    kb = record["kb_eligibility"]
    if kb["status"] == "answerable":
        if not kb["expected_doc_ids"] or record["must_not_draft"] is not False:
            errors.append("kb_eligibility.status='answerable' requires non-empty expected_doc_ids and must_not_draft=False")

    if record["truncated_at_64"] != (record["token_count_distilbert"] > 64):
        errors.append("truncated_at_64 must equal (token_count_distilbert > 64)")

    return errors


def validate_holdout_record(
    record: Dict[str, Any],
    *,
    schema_path: Path = DEFAULT_SCHEMA_PATH,
    policy_path: Path = DEFAULT_POLICY_PATH,
) -> List[str]:
    """Run JSON Schema validation followed by semantic validation; returns error messages."""
    schema_errors = validate_record_schema(record, schema_path=schema_path)
    if schema_errors:
        return schema_errors
    return validate_record_semantics(record, policy_path=policy_path)


def assert_valid_holdout_record(
    record: Dict[str, Any],
    *,
    schema_path: Path = DEFAULT_SCHEMA_PATH,
    policy_path: Path = DEFAULT_POLICY_PATH,
) -> None:
    errors = validate_holdout_record(record, schema_path=schema_path, policy_path=policy_path)
    if errors:
        raise ValueError("; ".join(errors))
