"""Domain types and port for runtime adaptive span masking."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class AdaptiveMaskingResult:
    """The outcome of masking one request."""

    masking_execution_id: str
    executed: bool
    fasttext_model_version: str
    algorithm_version: str
    configuration_version: str
    original_text: str
    masked_text: str
    predictive_entropy: float | None
    normalized_entropy: float | None
    target_rate: float | None
    actual_rate: float | None
    masking_budget_tokens: int | None
    tokens: list[str]
    masked_token_indices: list[int]
    protected_tokens: list[bool]
    protection_reasons: list[str | None]
    token_importances: list[float]
    skip_reason: str | None
    failure_reason: str | None
    execution_status: str  # "EXECUTED", "SKIPPED", "FAILED", "NOT_CONFIGURED"
    duration_ms: int


class AdaptiveMasker(Protocol):
    """Port for adaptive masking of an incoming request before classification."""

    @property
    def enabled(self) -> bool:
        """True when adaptive masking is configured and ready."""
        ...

    def mask(self, text: str) -> AdaptiveMaskingResult:
        """Mask one request and return its execution record."""
        ...
