"""Bounded retries within a shared deadline budget for model adapters (NFR-07, ERR-09..ERR-13)."""

from collections.abc import Callable
from dataclasses import dataclass

from app.drafting.domain import RequestBudget, TokenUsage


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    """The budget and the retries of a model step (settings: `llm_*`, `judge_*`).

    Attributes:
        budget_seconds: The budget of the whole step, retries and waits included.
        attempt_timeout_seconds: The timeout of one attempt.
        max_attempts: The number of attempts, the first one included.
        backoff_base_seconds: The backoff before the second attempt; it doubles after.
        backoff_max_seconds: The longest backoff.
    """

    budget_seconds: float
    attempt_timeout_seconds: float
    max_attempts: int
    backoff_base_seconds: float
    backoff_max_seconds: float


@dataclass(frozen=True, slots=True)
class AttemptFailure[E: Exception]:
    """Retry metadata normalized from a transport or judge failure.

    Attributes:
        cause: Original exception raised by the underlying client.
        usage: Token usage returned with the failed attempt, if any.
        retryable: Whether the failure category is transient.
        retry_after_seconds: Server-requested wait before retrying.
        retry_forbidden: Whether the response explicitly forbids immediate retries.
        requires_retry_after: When true, do not retry unless `retry_after_seconds` is set.
    """

    cause: E
    usage: TokenUsage | None
    retryable: bool
    retry_after_seconds: float | None = None
    retry_forbidden: bool = False
    requires_retry_after: bool = False


@dataclass(frozen=True, slots=True)
class RetryTarget[T, E: Exception]:
    """Adapter hooks passed to `RetryExecutor` so retry and budget rules stay shared."""

    call: Callable[[float], T]
    error_type: type[E]
    classify_error: Callable[[E], AttemptFailure[E]]
    read_usage: Callable[[T], TokenUsage | None]
    attach_usage: Callable[[T, TokenUsage | None], T]
    build_terminal_error: Callable[[AttemptFailure[E] | None, TokenUsage | None], Exception]


@dataclass(frozen=True, slots=True)
class RetryExecutor:
    """Run bounded retries against a shared `RequestBudget` with jittered backoff."""

    policy: RetryPolicy
    monotonic: Callable[[], float]
    sleep: Callable[[float], None]
    random: Callable[[], float]

    def execute[T, E: Exception](
        self,
        target: RetryTarget[T, E],
        budget: RequestBudget | None,
        min_reserve_seconds: float = 0.0,
    ) -> T:
        """Execute `target.call` with retries until success, exhaustion, or non-retryable failure.

        Args:
            target: Adapter call and failure normalization callbacks.
            budget: Optional shared request budget; created from `policy.budget_seconds` when None.
            min_reserve_seconds: Minimum seconds that must remain after backoff before retrying.

        Returns:
            The successful reply updated with cumulative usage across all attempts.
        """
        active_budget = budget or RequestBudget(
            self.monotonic() + self.policy.budget_seconds, self.monotonic
        )
        usage: TokenUsage | None = None
        last_failure: AttemptFailure[E] | None = None
        for attempt in range(self.policy.max_attempts):
            remaining = active_budget.remaining()
            if remaining <= 0:
                break
            try:
                reply = target.call(min(self.policy.attempt_timeout_seconds, remaining))
            except target.error_type as error:
                last_failure = target.classify_error(error)
                usage = added_usage(usage, last_failure.usage)
                active_budget.add_usage(last_failure.usage)
                delay = self._retry_delay(last_failure, attempt)
                remaining_after = active_budget.remaining()
                if (
                    delay is None
                    or attempt + 1 >= self.policy.max_attempts
                    or delay >= remaining_after
                    or (remaining_after - delay) <= min_reserve_seconds
                ):
                    raise target.build_terminal_error(last_failure, usage) from error
                self.sleep(delay)
            else:
                reply_usage = target.read_usage(reply)
                active_budget.add_usage(reply_usage)
                return target.attach_usage(reply, added_usage(usage, reply_usage))
        raise target.build_terminal_error(last_failure, usage)

    def _retry_delay[E: Exception](self, failure: AttemptFailure[E], attempt: int) -> float | None:
        if not failure.retryable or failure.retry_forbidden:
            return None
        if failure.retry_after_seconds is not None:
            return failure.retry_after_seconds
        if failure.requires_retry_after:
            return None
        backoff = min(
            self.policy.backoff_base_seconds * 2**attempt, self.policy.backoff_max_seconds
        )
        return self.random() * backoff


def added_usage(total: TokenUsage | None, more: TokenUsage | None) -> TokenUsage | None:
    """Sum optional token usage counts across retries."""
    if total is None:
        return more
    if more is None:
        return total
    return total + more
