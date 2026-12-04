"""Unit tests for `BudgetedDraftJudge` and `GeminiJudgeClient` retry propagation (ADR-0043)."""

from http import HTTPStatus

import httpx
import pytest
from pydantic import SecretStr

from app.drafting import (
    JudgeCallError,
    JudgeFailure,
    JudgeRequest,
    JudgeStatus,
    OrderFact,
    PolicySource,
    RequestBudget,
    TokenUsage,
)
from app.drafting.adapters.budgeted_draft_client import RetryPolicy
from app.drafting.adapters.budgeted_draft_judge import BudgetedDraftJudge
from app.drafting.adapters.gemini import GeminiOptions
from app.drafting.adapters.gemini_judge import GeminiJudgeClient
from app.platform.adapters.egress import create_egress_client, packaged_egress_allow_list
from tests.unit.drafting.fakes import (
    API_KEY,
    Scripted,
    ScriptedNetwork,
    error_response,
    gemini_response,
    judge_pass_payload,
    retry_info,
)
from tests.unit.platform.fakes import FakeClock

_REQUEST = JudgeRequest(
    message="Where is my order [ORDER_ID_1]?",
    intent="track_order",
    draft_text="Your order is in_transit [S2].",
    cited_source_ids=("S2",),
    is_clarification=False,
    policy_sources=(
        PolicySource(
            source_id="S1",
            document_id="SAMPLE-DELIVERY-001",
            version="1.0",
            title="Delivery policy",
            snippet="Standard orders arrive in 3-5 business days.",
        ),
    ),
    order_facts=(OrderFact(source_id="S2", field="shipment_status", value="in_transit"),),
    requires_authority=False,
)


class _ManualTimer:
    def __init__(self, initial: float = 0.0) -> None:
        self.now = initial
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def _gemini_judge(network: ScriptedNetwork) -> GeminiJudgeClient:
    http_client = create_egress_client(packaged_egress_allow_list().llm_hosts, network)
    options = GeminiOptions(
        model="gemini-3.5-flash-lite",
        api_key=SecretStr(API_KEY),
        max_output_tokens=256,
        temperature=0.0,
    )
    return GeminiJudgeClient(http_client, options, "Judge instructions.", FakeClock())


def _policy(*, max_attempts: int = 2, attempt_timeout_seconds: float = 4.5) -> RetryPolicy:
    return RetryPolicy(
        budget_seconds=10.0,
        attempt_timeout_seconds=attempt_timeout_seconds,
        max_attempts=max_attempts,
        backoff_base_seconds=0.25,
        backoff_max_seconds=2.0,
    )


def _budgeted_judge(
    script: list[Scripted], timer: _ManualTimer, policy: RetryPolicy | None = None
) -> tuple[ScriptedNetwork, BudgetedDraftJudge]:
    network = ScriptedNetwork(script)
    judge = BudgetedDraftJudge(
        _gemini_judge(network),
        policy or _policy(),
        timer.monotonic,
        timer.sleep,
        lambda: 0.5,
    )
    return network, judge


def test_judge_retries_transient_timeout_within_shared_budget() -> None:
    """Timeout on attempt 1 retries within remaining budget and accounts usage once."""
    timer = _ManualTimer()
    network, judge = _budgeted_judge(
        [
            httpx.ReadTimeout("timed out"),
            gemini_response(
                judge_pass_payload(),
                usage={"promptTokenCount": 20, "candidatesTokenCount": 10, "thoughtsTokenCount": 4},
            ),
        ],
        timer,
    )
    budget = RequestBudget(timer.monotonic() + 10.0, timer.monotonic)

    verdict = judge.evaluate(_REQUEST, timeout_seconds=4.5, budget=budget)

    assert verdict.status is JudgeStatus.PASS
    assert judge.model_name == "gemini-3.5-flash-lite"
    expected_attempts = 2
    assert len(network.requests) == expected_attempts
    assert timer.sleeps == [0.125]
    assert verdict.usage == TokenUsage(input_token_count=20, output_token_count=14)
    assert budget.usage == TokenUsage(input_token_count=20, output_token_count=14)


def test_judge_does_not_retry_rate_limit_without_retry_after() -> None:
    """429 without Retry-After fails immediately so RPM pressure is not amplified."""
    timer = _ManualTimer()
    network, judge = _budgeted_judge(
        [
            error_response(HTTPStatus.TOO_MANY_REQUESTS, body={"error": {"message": "exhausted"}}),
            gemini_response(judge_pass_payload()),
        ],
        timer,
    )
    budget = RequestBudget(timer.monotonic() + 10.0, timer.monotonic)

    with pytest.raises(JudgeCallError) as exc_info:
        judge.evaluate(_REQUEST, timeout_seconds=4.5, budget=budget)

    assert exc_info.value.failure is JudgeFailure.UNAVAILABLE
    assert len(network.requests) == 1
    assert timer.sleeps == []


def test_judge_retries_rate_limit_when_retry_after_fits_budget() -> None:
    """429 with explicit Retry-After inside remaining budget waits and succeeds."""
    timer = _ManualTimer()
    network, judge = _budgeted_judge(
        [
            error_response(HTTPStatus.TOO_MANY_REQUESTS, body=retry_info("1s")),
            gemini_response(judge_pass_payload()),
        ],
        timer,
    )
    budget = RequestBudget(timer.monotonic() + 10.0, timer.monotonic)

    verdict = judge.evaluate(_REQUEST, timeout_seconds=4.5, budget=budget)

    assert verdict.status is JudgeStatus.PASS
    expected_attempts = 2
    assert len(network.requests) == expected_attempts
    assert timer.sleeps == [1.0]


def test_judge_does_not_retry_invalid_output() -> None:
    """Malformed judge JSON is treated as non-retryable and fails closed."""
    timer = _ManualTimer()
    network, judge = _budgeted_judge(
        [
            gemini_response(
                "{not-json",
                usage={"promptTokenCount": 9, "candidatesTokenCount": 2, "thoughtsTokenCount": 1},
            ),
            gemini_response(judge_pass_payload()),
        ],
        timer,
    )
    budget = RequestBudget(timer.monotonic() + 10.0, timer.monotonic)

    with pytest.raises(JudgeCallError) as exc_info:
        judge.evaluate(_REQUEST, timeout_seconds=4.5, budget=budget)

    assert exc_info.value.failure is JudgeFailure.INVALID_OUTPUT
    assert exc_info.value.usage == TokenUsage(input_token_count=9, output_token_count=3)
    assert budget.usage == TokenUsage(input_token_count=9, output_token_count=3)
    assert len(network.requests) == 1


def test_judge_skips_retry_when_backoff_exceeds_remaining_budget() -> None:
    """When retry delay would exhaust remaining budget, stop without sleeping."""
    timer = _ManualTimer()
    network, judge = _budgeted_judge(
        [
            error_response(HTTPStatus.TOO_MANY_REQUESTS, body=retry_info("2s")),
            gemini_response(judge_pass_payload()),
        ],
        timer,
    )
    budget = RequestBudget(timer.monotonic() + 1.5, timer.monotonic)

    with pytest.raises(JudgeCallError) as exc_info:
        judge.evaluate(_REQUEST, timeout_seconds=4.5, budget=budget)

    assert exc_info.value.failure is JudgeFailure.UNAVAILABLE
    assert len(network.requests) == 1
    assert timer.sleeps == []
