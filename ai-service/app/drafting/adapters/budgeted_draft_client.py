"""The LLM step of `main` within its budget: bounded retries of one Gemini call (NFR-07).

The budget covers the whole step, retries and waits included, and is at most 10 seconds
(NFR-07, ERR-10). Each attempt gets the smaller of its own timeout and what remains of the
budget (ERR-09). Only a timeout, a connection error, a `502`, `503`, or `504`, or a rate limit
is retried (ERR-12). A retry waits the delay that Gemini asked for, or else an exponential
backoff with full jitter (ERR-13); a rate limit without a delay, a hard quota, or a wait
longer than the rest of the budget ends the step at once. When the step gives no reply, the
draft outcome says why, and the tokens of every answered attempt still count.

The budget is checked before each attempt and before each wait, but httpx applies the timeout
of an attempt to each phase of the request (connect, write, read, and pool), not to the whole
request. In the worst case one attempt, and so the whole step, runs past its time; `main`
stated the same limit (README.md, Known limits).
"""

import dataclasses
from collections.abc import Callable
from typing import Protocol

from app.drafting.adapters.gemini import GeminiCallError, GeminiFailure
from app.drafting.adapters.retry_budget import (
    AttemptFailure,
    RetryExecutor,
    RetryPolicy,
    RetryTarget,
)
from app.drafting.domain import (
    DraftReply,
    DraftRequest,
    LlmCallError,
    LlmFailure,
    RequestBudget,
    TokenUsage,
)


class _ModelCall(Protocol):
    def call(self, request: DraftRequest, timeout_seconds: float) -> DraftReply: ...


__all__ = ["BudgetedDraftWriter", "RetryPolicy"]


class BudgetedDraftWriter:
    """Implement the `DraftWriter` port with Gemini, within the budget of the LLM step."""

    def __init__(
        self,
        model: _ModelCall,
        policy: RetryPolicy,
        monotonic: Callable[[], float],
        sleep: Callable[[float], None],
        random: Callable[[], float],
    ) -> None:
        """Keep the model call, the policy, and the sources of time and randomness.

        Args:
            model: One call of the model.
            policy: The budget and the retries.
            monotonic: A clock in seconds that never goes back.
            sleep: Waits a number of seconds.
            random: A number from 0 up to 1, for the jitter of the backoff.
        """
        self._model = model
        self._policy = policy
        self._monotonic = monotonic
        self._sleep = sleep
        self._random = random

    def write(
        self,
        request: DraftRequest,
        budget: RequestBudget | None = None,
        min_reserve_seconds: float = 0.0,
    ) -> DraftReply:
        """Draft one reply, retrying within the budget.

        Args:
            request: What the LLM receives.
            budget: Optional shared request-level budget. When omitted, a per-call budget from
                `policy.budget_seconds` is created.
            min_reserve_seconds: Minimum seconds to keep in `budget` before retrying, so a
                downstream judge call is not starved by retries.

        Returns:
            The draft before the grounding check, or the finding that the sources do not
            answer the request, with the tokens of every attempt.

        Raises:
            LlmCallError: The step gave no reply within the budget and the attempts.
        """
        runner = RetryExecutor(self._policy, self._monotonic, self._sleep, self._random)
        target = RetryTarget[DraftReply, GeminiCallError](
            call=lambda timeout_seconds: self._model.call(request, timeout_seconds),
            error_type=GeminiCallError,
            classify_error=_classify_gemini_error,
            read_usage=lambda reply: reply.usage,
            attach_usage=_with_usage,
            build_terminal_error=_terminal_llm_error,
        )
        return runner.execute(target, budget, min_reserve_seconds=min_reserve_seconds)


def _classify_gemini_error(error: GeminiCallError) -> AttemptFailure[GeminiCallError]:
    return AttemptFailure(
        cause=error,
        usage=error.usage,
        retryable=error.failure.retryable,
        retry_after_seconds=error.retry_after_seconds,
        retry_forbidden=error.retry_forbidden,
        requires_retry_after=error.failure is GeminiFailure.RATE_LIMITED,
    )


def _terminal_llm_error(
    failure: AttemptFailure[GeminiCallError] | None, usage: TokenUsage | None
) -> LlmCallError:
    if failure is None:
        return LlmCallError(LlmFailure.UNAVAILABLE, usage)
    return LlmCallError(failure.cause.failure.llm_failure, usage)


def _with_usage(reply: DraftReply, usage: TokenUsage | None) -> DraftReply:
    # The reply carries the tokens of every attempt, not only those of the last one.
    return dataclasses.replace(reply, usage=usage or reply.usage)
