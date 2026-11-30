"""Text preprocessing for intent classification, matching training (DATA-59).

Numbered placeholders such as ``[ORDER_ID_1]`` are mapped to their type alone (``[ORDER_ID]``)
so serving tokenizes pseudonymized text identically to training.
"""

import re

# Placeholder types from ADR-0010 (placeholder syntax).
PLACEHOLDER_TYPES: tuple[str, ...] = (
    "NAME",
    "EMAIL",
    "PHONE",
    "CARD",
    "ADDRESS",
    "ORDER_ID",
    "TRACKING_ID",
    "TRANSACTION_ID",
    "LITERAL",
)
_NUMBERED = re.compile(r"\[(" + "|".join(PLACEHOLDER_TYPES) + r")_[1-9][0-9]{0,2}\]")

# Action verbs that are protected from masking (same as training-time span masking).
CORE_ACTION_VERBS = (
    "cancel",
    "track",
    "refund",
    "check",
    "stop",
    "send",
    "tell",
    "explain",
    "update",
    "start",
    "change",
    "close",
    "give",
    "return",
    "connect",
    "reset",
    "add",
    "show",
    "find",
    "confirm",
)


def normalize_placeholders(text: str) -> str:
    """Map ``[TYPE_n]`` to ``[TYPE]``; every other character is left unchanged.

    Args:
        text: The pseudonymized customer message.

    Returns:
        The message with numbered placeholder counters stripped.
    """
    return _NUMBERED.sub(lambda match: f"[{match.group(1)}]", text)
