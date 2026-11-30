"""Deterministic protected-token rules and adaptive span masking at inference time.

Ports the algorithm of `pipeline/training/span_masking.py` (`adaptive_span_mask`) to
ai-service so the same masking is applied to live requests before DistilBERT classifies them.
Nothing here imports pipeline code: ai-service must not import `pipeline` (pyproject.toml).
The algorithm and its protection rules are identical to the training-time version.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from typing import Literal

from app.intent.domain.preprocessing import CORE_ACTION_VERBS, PLACEHOLDER_TYPES

ALGORITHM_VERSION = "adaptive-span-masking-v1"

MaskMode = Literal["none", "random", "entropy_only", "adaptive"]
MaskReplacement = Literal["mask_token", "delete"]

_EDGE_PUNCT = re.compile(r"^[^\w\[]+|[^\w\]]+$")
_PROTECTED_PLACEHOLDERS = frozenset({f"[{p.lower()}]" for p in PLACEHOLDER_TYPES} | {"[mask]"})
_NEGATIONS = frozenset(
    {
        "not",
        "never",
        "no",
        "none",
        "cannot",
        "can't",
        "don't",
        "doesn't",
        "didn't",
        "won't",
        "wouldn't",
        "couldn't",
        "shouldn't",
        "without",
        "neither",
        "nor",
    }
)
_ACTION_WORDS = frozenset(CORE_ACTION_VERBS) | frozenset({"delete", "escalate"})
_ORDER_WORDS = re.compile(
    r"\b(my|the|an|this|that)\s+(order|purchase|package|parcel|shipment|delivery)\b",
    re.I,
)


@dataclass(frozen=True, slots=True)
class SpanMaskingConfig:
    """Configuration for inference-time adaptive span masking."""

    mask_mode: MaskMode = "adaptive"
    mask_replacement: MaskReplacement = "mask_token"
    r_min: float = 0.10
    r_max: float = 0.30
    max_span_length: int = 3
    max_entropy: float = 0.85
    min_eligible_tokens: int = 2
    epsilon: float = 0.05
    tau_pos: float = 0.20
    tau_neg: float = 0.20

    def config_version(self) -> str:
        """Deterministic 12-character hash of the masking configuration."""
        payload = json.dumps(asdict(self), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]


@dataclass(frozen=True, slots=True)
class MaskResult:
    """The result of masking one message."""

    masked_text: str
    target_rate: float
    actual_rate: float
    skip_reason: str | None
    masked_token_indices: list[int]
    protected_tokens: list[bool]
    protection_reasons: list[str | None]
    masking_budget_tokens: int = 0


def _norm_token(token: str) -> str:
    return _EDGE_PUNCT.sub("", token.lower())


def _protected_token_mask(tokens: Sequence[str]) -> tuple[list[bool], list[str | None]]:
    """Return protected flags and reasons for each token."""
    n = len(tokens)
    protected = [False] * n
    reasons: list[str | None] = [None] * n
    normed = [_norm_token(tok) for tok in tokens]

    for i, word in enumerate(normed):
        if word in _PROTECTED_PLACEHOLDERS:
            protected[i] = True
            reasons[i] = "placeholder"
            continue
        if word in _NEGATIONS:
            protected[i] = True
            reasons[i] = "negation"
            continue
        if word in _ACTION_WORDS:
            protected[i] = True
            reasons[i] = "action_word"
            continue
        if any(p in word for p in _PROTECTED_PLACEHOLDERS):
            protected[i] = True
            reasons[i] = "placeholder"

    for i in range(n - 1):
        pair = f"{normed[i]} {normed[i + 1]}"
        if _ORDER_WORDS.search(pair):
            protected[i] = True
            protected[i + 1] = True
            reasons[i] = "order_reference"
            reasons[i + 1] = "order_reference"

    return protected, reasons


def _token_tier(importance: float, config: SpanMaskingConfig) -> int | None:
    if importance > config.tau_pos or importance < -config.tau_neg:
        return None
    if abs(importance) <= config.epsilon:
        return 0
    if importance > config.epsilon:
        return 1
    return 2


def _candidate_spans(eligible_indices: list[int], max_span_length: int) -> list[tuple[int, int]]:
    """Partition contiguous eligible runs into non-overlapping spans up to max_span_length."""
    if not eligible_indices:
        return []
    spans: list[tuple[int, int]] = []
    run_start = eligible_indices[0]
    prev = eligible_indices[0]
    for idx in eligible_indices[1:]:
        if idx == prev + 1:
            prev = idx
            continue
        spans.extend(_chunk_run(run_start, prev + 1, max_span_length))
        run_start = idx
        prev = idx
    spans.extend(_chunk_run(run_start, prev + 1, max_span_length))
    return spans


def _chunk_run(start: int, end: int, max_span_length: int) -> list[tuple[int, int]]:
    return [(pos, min(pos + max_span_length, end)) for pos in range(start, end, max_span_length)]


def _apply_spans(
    tokens: Sequence[str],
    selected_spans: list[tuple[int, int]],
    replacement: MaskReplacement,
) -> str:
    if not selected_spans:
        return " ".join(tokens)
    selected_sorted = sorted(selected_spans)
    out: list[str] = []
    cursor = 0
    for start, end in selected_sorted:
        out.extend(tokens[cursor:start])
        if replacement == "mask_token":
            out.append("[MASK]")
        cursor = end
    out.extend(tokens[cursor:])
    return " ".join(out)


def _skipped_result(
    tokens: Sequence[str],
    target_rate: float,
    skip_reason: str | None,
    protection: tuple[list[bool], list[str | None]],
    budget: int = 0,
) -> MaskResult:
    protected, reasons = protection
    return MaskResult(
        masked_text=" ".join(tokens),
        target_rate=target_rate,
        actual_rate=0.0,
        skip_reason=skip_reason,
        masked_token_indices=[],
        protected_tokens=protected,
        protection_reasons=reasons,
        masking_budget_tokens=budget,
    )


def _eligible_and_rate(
    tokens: Sequence[str],
    importances: Sequence[float],
    normalized_entropy: float,
    config: SpanMaskingConfig,
    protected: Sequence[bool],
) -> tuple[list[int], float]:
    n = len(tokens)
    if config.mask_mode == "random":
        return list(range(n)), config.r_min
    target_rate = config.r_min + (config.r_max - config.r_min) * normalized_entropy
    if config.mask_mode == "entropy_only":
        return [i for i in range(n) if not protected[i]], target_rate
    eligible = [
        i for i in range(n) if not protected[i] and _token_tier(importances[i], config) is not None
    ]
    return eligible, target_rate


def _select_spans(
    spans: list[tuple[int, int]],
    importances: Sequence[float],
    budget: int,
    config: SpanMaskingConfig,
) -> tuple[list[tuple[int, int]], int]:
    if config.mask_mode in ("random", "entropy_only"):
        ranked = list(spans)
    else:

        def _span_key(span: tuple[int, int]) -> tuple[int, float, int]:
            s, e = span
            max_tier = max(_token_tier(importances[i], config) or 0 for i in range(s, e))
            mean_abs = sum(abs(importances[i]) for i in range(s, e)) / (e - s)
            return (max_tier, mean_abs, s)

        ranked = sorted(spans, key=_span_key)

    selected: list[tuple[int, int]] = []
    masked_tokens = 0
    for s, e in ranked:
        span_len = e - s
        if masked_tokens + span_len > budget and selected:
            continue
        if masked_tokens >= budget:
            break
        selected.append((s, e))
        masked_tokens += span_len
    return selected, masked_tokens


def adaptive_span_mask(
    tokens: Sequence[str],
    importances: Sequence[float],
    normalized_entropy: float,
    config: SpanMaskingConfig,
) -> MaskResult:
    """Mask low-importance eligible spans within the entropy-guided budget.

    Returns the masked text, target and actual rates, the skip reason, and per-token
    masking/protection metadata.
    """
    n = len(tokens)
    if n == 0:
        return MaskResult(
            masked_text="",
            target_rate=0.0,
            actual_rate=0.0,
            skip_reason="empty_input",
            masked_token_indices=[],
            protected_tokens=[],
            protection_reasons=[],
        )
    if config.mask_mode == "none":
        return MaskResult(
            masked_text=" ".join(tokens),
            target_rate=0.0,
            actual_rate=0.0,
            skip_reason=None,
            masked_token_indices=[],
            protected_tokens=[False] * n,
            protection_reasons=[None] * n,
            masking_budget_tokens=0,
        )
    protection = _protected_token_mask(tokens)
    protected, reasons = protection
    if config.mask_mode in ("entropy_only", "adaptive") and normalized_entropy > config.max_entropy:
        return _skipped_result(tokens, 0.0, "high_entropy", protection)

    eligible, target_rate = _eligible_and_rate(
        tokens, importances, normalized_entropy, config, protected
    )
    budget = max(1, round(target_rate * n)) if target_rate > 0.0 else 0
    has_enough = n >= config.min_eligible_tokens and len(eligible) >= config.min_eligible_tokens
    spans = _candidate_spans(eligible, config.max_span_length) if has_enough and budget > 0 else []
    if not spans:
        skip = (
            "min_eligible_tokens"
            if not has_enough
            else ("budget_zero" if budget <= 0 else "min_eligible_tokens")
        )
        result = _skipped_result(tokens, target_rate, skip, protection, budget)
    else:
        selected, masked_tokens = _select_spans(spans, importances, budget, config)
        masked_set = {i for s, e in selected for i in range(s, e)}
        result = MaskResult(
            masked_text=_apply_spans(tokens, selected, config.mask_replacement),
            target_rate=target_rate,
            actual_rate=masked_tokens / n,
            skip_reason=None,
            masked_token_indices=sorted(masked_set),
            protected_tokens=protected,
            protection_reasons=reasons,
            masking_budget_tokens=budget,
        )
    return result
