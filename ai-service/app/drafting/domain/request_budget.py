"""Shared request-level deadline and cumulative token accounting for one drafting run (NFR-07)."""

from collections.abc import Callable

from app.drafting.domain.llm_call import TokenUsage


class RequestBudget:
    """Tracks remaining wall-clock time and cumulative token usage across LLM calls."""

    def __init__(self, deadline: float, monotonic: Callable[[], float]) -> None:
        """Initialize a shared budget ending at `deadline`.

        Args:
            deadline: Monotonic timestamp in seconds when the LLM phase expires.
            monotonic: Clock function in seconds that never goes backward.
        """
        self._deadline = deadline
        self._monotonic = monotonic
        self._usage: TokenUsage | None = None

    @property
    def usage(self) -> TokenUsage | None:
        """Cumulative token usage recorded across all LLM calls in this request."""
        return self._usage

    def remaining(self) -> float:
        """Remaining wall-clock seconds before the deadline, clamped at 0.0."""
        return max(0.0, self._deadline - self._monotonic())

    def exhausted(self) -> bool:
        """Whether the deadline has been reached or passed."""
        return self.remaining() <= 0.0

    def can_run(self, min_seconds: float) -> bool:
        """Whether at least `min_seconds` remain in the budget."""
        return self.remaining() >= min_seconds

    def add_usage(self, more: TokenUsage | None) -> None:
        """Accumulate token usage from an answered LLM attempt."""
        if more is None:
            return
        self._usage = more if self._usage is None else self._usage + more
