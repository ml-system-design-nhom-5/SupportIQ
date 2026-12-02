"""Canonical 46 intent taxonomy, routing enums, and YAML contract parser."""

from enum import StrEnum
from typing import NewType

__all__ = (
    "DEFAULT_MIN_TOP_PROBABILITY",
    "DEFAULT_MIN_TOP_TWO_GAP",
    "DRAFTABLE_INTENTS",
    "IN_SCOPE_INTENTS",
    "SENSITIVE_INTENTS",
    "FetchPolicy",
    "IntentName",
    "PlaceholderMode",
    "RoutingOutcome",
    "ScoreKind",
    "parse_intent_labels_yaml",
)

IntentName = NewType("IntentName", str)

DEFAULT_MIN_TOP_PROBABILITY = 0.70
DEFAULT_MIN_TOP_TWO_GAP = 0.10

DRAFTABLE_INTENTS: frozenset[IntentName] = frozenset(
    {
        IntentName("track_order"),
        IntentName("cancel_order"),
        IntentName("delivery_time"),
        IntentName("delivery_issue"),
        IntentName("shipping_costs"),
        IntentName("return_policy"),
        IntentName("return_product"),
        IntentName("refund_policy"),
        IntentName("request_refund"),
        IntentName("refund_status"),
        IntentName("payment_issue"),
    }
)

IN_SCOPE_INTENTS: frozenset[IntentName] = DRAFTABLE_INTENTS | frozenset({IntentName("human_agent")})

SENSITIVE_INTENTS: frozenset[IntentName] = frozenset(
    {
        IntentName("cancel_order"),
        IntentName("request_refund"),
        IntentName("return_product"),
        IntentName("payment_issue"),
    }
)


class ScoreKind(StrEnum):
    """Probability capability exposed by an evaluated classifier."""

    PROBABILITIES = "probabilities"
    MARGIN_ONLY = "margin_only"


class RoutingOutcome(StrEnum):
    """Simulated product routing outcome derived from model outputs."""

    DRAFT = "draft"
    ABSTAIN = "abstain"
    ESCALATE = "escalate"


class FetchPolicy(StrEnum):
    """Whether remote model downloads are permitted or restricted to local cache."""

    ALLOW_NETWORK = "allow_network"
    CACHE_ONLY = "cache_only"


class PlaceholderMode(StrEnum):
    """How numbered placeholders such as `[ORDER_ID_1]` are passed to classifiers."""

    RAW = "raw"
    TYPE_ONLY = "type_only"


def parse_intent_labels_yaml(yaml_text: str) -> tuple[IntentName, ...]:
    """Parse canonical intent labels from `contracts/schemas/IntentLabel.yaml`."""
    labels: list[IntentName] = []
    in_enum_block = False
    for raw_line in yaml_text.splitlines():
        stripped = raw_line.strip()
        if stripped == "enum:":
            in_enum_block = True
            continue
        if in_enum_block and raw_line.startswith("  - "):
            labels.append(IntentName(raw_line[4:].strip()))
            continue
        if in_enum_block and stripped and not raw_line.startswith(" "):
            break
    return tuple(labels)
