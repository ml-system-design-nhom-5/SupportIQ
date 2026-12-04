"""Bounded retry wrapper for the runtime `DraftJudge` within the NFR-07 budget (ADR-0043)."""

import dataclasses
from collections.abc import Callable

from app.drafting.adapters.retry_budget import (
    AttemptFailure,
    RetryExecutor,
    RetryPolicy,
    RetryTarget,
)
from app.drafting.domain import (
    DraftJudge,
    JudgeCallError,
    JudgeFailure,
    JudgeRequest,
    JudgeVerdict,
    RequestBudget,
    TokenUsage,
)


class BudgetedDraftJudge:
    """Wrap a `DraftJudge` with bounded retries inside the shared request budget."""

    def __init__(
        self,
        judge: DraftJudge,
        policy: RetryPolicy,
        monotonic: Callable[[], float],
        sleep: Callable[[float], None],
        random: Callable[[], float],
    ) -> None:
        """Store the underlying judge client, retry policy, and timing primitives.

        Args:
            judge: Single-attempt `DraftJudge` implementation.
            policy: Budget and retry configuration for the judge step.
            monotonic: Monotonic clock in seconds.
            sleep: Sleep function used for retry backoffs.
            random: Uniform random generator in `[0, 1)` for full jitter.
        """
        self._judge = judge
        self._policy = policy
        self._monotonic = monotonic
        self._sleep = sleep
        self._random = random

    @property
    def model_name(self) -> str:
        """Return the underlying judge model identifier."""
        return self._judge.model_name

    def evaluate(
        self,
        request: JudgeRequest,
        timeout_seconds: float,
        budget: RequestBudget | None = None,
    ) -> JudgeVerdict:
        """Evaluate one draft, retrying transient failures within `budget` and `timeout_seconds`.

        Args:
            request: Draft and grounded evidence payload for evaluation.
            timeout_seconds: Upper bound for a single judge attempt.
            budget: Optional shared request budget; when omitted, derives one from timeout.

        Returns:
            The judge verdict with cumulative token usage across attempts.

        Raises:
            JudgeCallError: All attempts failed or the budget was exhausted.
        """
        attempt_limit = (
            min(self._policy.attempt_timeout_seconds, timeout_seconds)
            if timeout_seconds > 0
            else 0.0
        )
        attempt_policy = dataclasses.replace(self._policy, attempt_timeout_seconds=attempt_limit)
        active_budget = budget or RequestBudget(
            self._monotonic() + min(self._policy.budget_seconds, max(timeout_seconds, 0.0)),
            self._monotonic,
        )
        runner = RetryExecutor(attempt_policy, self._monotonic, self._sleep, self._random)
        target = RetryTarget[JudgeVerdict, JudgeCallError](
            call=lambda per_attempt_timeout: self._judge.evaluate(request, per_attempt_timeout),
            error_type=JudgeCallError,
            classify_error=_classify_judge_error,
            read_usage=lambda verdict: verdict.usage,
            attach_usage=_with_verdict_usage,
            build_terminal_error=_terminal_judge_error,
        )
        return runner.execute(target, active_budget)


def _classify_judge_error(error: JudgeCallError) -> AttemptFailure[JudgeCallError]:
    return AttemptFailure(
        cause=error,
        usage=error.usage,
        retryable=error.retryable,
        retry_after_seconds=error.retry_after_seconds,
        retry_forbidden=error.retry_forbidden,
    )


def _with_verdict_usage(verdict: JudgeVerdict, usage: TokenUsage | None) -> JudgeVerdict:
    return dataclasses.replace(verdict, usage=usage or verdict.usage)


def _terminal_judge_error(
    failure: AttemptFailure[JudgeCallError] | None, usage: TokenUsage | None
) -> JudgeCallError:
    if failure is None:
        return JudgeCallError(JudgeFailure.UNAVAILABLE, usage)
    return JudgeCallError(failure.cause.failure, usage)
