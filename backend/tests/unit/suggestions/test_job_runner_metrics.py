"""Tests of the metrics that `SuggestionJobRunner` records after its commits (LOG-24).

A stored result records its outcome, reason codes, duration, steps, tokens, cost, and masks;
each failed call to ai-service and each lease expiration counts once; a commit that fails
records nothing of what it would have stored (telemetry export and dashboards design).
"""

from dataclasses import replace

import pytest

from app.platform import DatabaseUnavailableError, MetricName
from app.pseudonymization import DetectorError
from app.suggestions import (
    AiReasonCode,
    AiServiceContractError,
    ClaimedJob,
    ReceivedAnalysis,
)
from app.suggestions.domain import LlmUsage, MaskCounts
from tests.unit.suggestions.builders import (
    PREDICTED_INTENT,
    SUGGESTION_ID,
    TICKET_ID,
    build_analysis,
    build_draft_ready,
    received_draft,
)
from tests.unit.suggestions.fakes import FakeAiService, FakePseudonymizer
from tests.unit.suggestions.job_runner_fakes import (
    JOB,
    OWN_ANALYSIS_BODY,
    QUEUE_SETTINGS,
    RUN_AFTER_MS,
    Harness,
    SupersedingAiService,
    build_harness,
)

LLM_USAGE = LlmUsage(input_token_count=1_200, output_token_count=300, cost_micro_usd=450)
MASKS = MaskCounts(email=1, phone=0, card=2)
# The transactions of a job, in order: the input, the request, then each stored result.
FIRST_RESULT_TRANSACTION = 3


def attributes_of(harness: Harness, name: MetricName) -> list[dict[str, str]]:
    return [dict(reading.attributes) for reading in harness.metrics.of(name)]


def values_of(harness: Harness, name: MetricName) -> list[float]:
    return [reading.value for reading in harness.metrics.of(name)]


@pytest.mark.anyio
async def test_a_stored_draft_counts_one_outcome_and_each_of_its_reason_codes() -> None:
    codes = (AiReasonCode.REQUIRES_AUTHORITY, AiReasonCode.LOW_CONFIDENCE)
    harness = build_harness(
        ai_service=FakeAiService(
            analysis_result=ReceivedAnalysis(build_analysis(), OWN_ANALYSIS_BODY),
            draft_result=received_draft(build_draft_ready(reason_codes=codes)),
        )
    )

    await harness.runner.run(JOB)

    assert attributes_of(harness, MetricName.SUGGESTION_OUTCOMES) == [
        {"draft_status": "draft_ready"}
    ]
    assert attributes_of(harness, MetricName.SUGGESTION_REASON_CODES) == [
        {"reason_code": "requires_authority"},
        {"reason_code": "low_confidence"},
    ]


@pytest.mark.anyio
async def test_a_stored_draft_records_the_time_since_its_suggestion_was_created() -> None:
    harness = build_harness()

    await harness.runner.run(JOB)

    (duration,) = harness.metrics.of(MetricName.SUGGESTION_DURATION)
    assert duration.value == RUN_AFTER_MS
    assert duration.attributes == {"trigger": "ticket_created", "draft_status": "draft_ready"}


@pytest.mark.anyio
async def test_each_stored_response_records_the_steps_that_it_carries() -> None:
    harness = build_harness()

    await harness.runner.run(JOB)

    readings = harness.metrics.of(MetricName.PIPELINE_STEP_DURATION)
    assert [(reading.attributes["step"], reading.value) for reading in readings] == [
        ("analysis", 179),
        ("total", 180),
        ("analysis", 180),
        ("llm", 3_900),
        ("total", 4_200),
    ]


@pytest.mark.anyio
async def test_a_stored_draft_with_llm_usage_records_its_tokens_and_cost() -> None:
    ready = build_draft_ready()
    with_usage = replace(ready, details=replace(ready.details, llm_usage=LLM_USAGE))
    harness = build_harness(
        ai_service=FakeAiService(
            analysis_result=ReceivedAnalysis(build_analysis(), OWN_ANALYSIS_BODY),
            draft_result=received_draft(with_usage),
        )
    )

    await harness.runner.run(JOB)

    assert attributes_of(harness, MetricName.LLM_TOKENS) == [
        {"direction": "input"},
        {"direction": "output"},
    ]
    assert values_of(harness, MetricName.LLM_TOKENS) == [1_200, 300]
    assert values_of(harness, MetricName.LLM_COST) == [450]


@pytest.mark.anyio
async def test_a_stored_draft_without_llm_usage_records_no_tokens_and_no_cost() -> None:
    harness = build_harness()

    await harness.runner.run(JOB)

    assert harness.metrics.of(MetricName.LLM_TOKENS) == ()
    assert harness.metrics.of(MetricName.LLM_COST) == ()


@pytest.mark.anyio
async def test_a_stored_draft_records_the_masks_of_each_type_zero_included() -> None:
    ready = build_draft_ready()
    with_masks = replace(ready, details=replace(ready.details, mask_counts=MASKS))
    harness = build_harness(
        ai_service=FakeAiService(
            analysis_result=ReceivedAnalysis(build_analysis(), OWN_ANALYSIS_BODY),
            draft_result=received_draft(with_masks),
        )
    )

    await harness.runner.run(JOB)

    readings = harness.metrics.of(MetricName.MASKING_APPLIED)
    assert [(reading.attributes["type"], reading.value) for reading in readings] == [
        ("email", 1),
        ("phone", 0),
        ("card", 2),
    ]


@pytest.mark.anyio
async def test_both_calls_failing_count_two_failed_calls_and_an_unavailable_outcome() -> None:
    harness = build_harness(ai_service=FakeAiService())

    await harness.runner.run(JOB)

    assert values_of(harness, MetricName.AI_SERVICE_UNAVAILABLE) == [1, 1]
    assert attributes_of(harness, MetricName.SUGGESTION_OUTCOMES) == [
        {"draft_status": "unavailable"}
    ]
    assert attributes_of(harness, MetricName.SUGGESTION_REASON_CODES) == [
        {"reason_code": "ai_service_unavailable"}
    ]
    assert attributes_of(harness, MetricName.SUGGESTION_DURATION) == [
        {"trigger": "ticket_created", "draft_status": "unavailable"}
    ]


@pytest.mark.anyio
async def test_a_failed_pseudonymization_records_an_unavailable_outcome_and_no_call() -> None:
    harness = build_harness(pseudonymizer=FakePseudonymizer(failure=DetectorError()))

    await harness.runner.run(JOB)

    assert harness.metrics.of(MetricName.AI_SERVICE_UNAVAILABLE) == ()
    assert attributes_of(harness, MetricName.SUGGESTION_REASON_CODES) == [
        {"reason_code": "pseudonymization_failed"}
    ]


@pytest.mark.anyio
async def test_a_job_out_of_attempts_counts_a_lease_expiration_and_its_outcome() -> None:
    claim = ClaimedJob(SUGGESTION_ID, TICKET_ID, attempt_number=QUEUE_SETTINGS.max_attempts + 1)
    harness = build_harness(attempt_number=claim.attempt_number)

    await harness.runner.run(claim)

    assert values_of(harness, MetricName.SUGGESTION_JOB_LEASE_EXPIRATIONS) == [1]
    assert attributes_of(harness, MetricName.SUGGESTION_OUTCOMES) == [
        {"draft_status": "unavailable"}
    ]


@pytest.mark.anyio
async def test_a_draft_whose_commit_fails_records_no_metric() -> None:
    harness = build_harness(
        intent_override=PREDICTED_INTENT, first_failing_commit=FIRST_RESULT_TRANSACTION
    )

    with pytest.raises(DatabaseUnavailableError):
        await harness.runner.run(JOB)

    assert harness.metrics.readings == []


@pytest.mark.anyio
async def test_an_analysis_whose_commit_fails_records_no_step_duration() -> None:
    harness = build_harness(first_failing_commit=FIRST_RESULT_TRANSACTION)

    with pytest.raises(ExceptionGroup):
        await harness.runner.run(JOB)

    assert harness.metrics.readings == []


@pytest.mark.anyio
async def test_an_unavailable_end_whose_commit_fails_counts_only_the_failed_calls() -> None:
    harness = build_harness(
        ai_service=FakeAiService(), first_failing_commit=FIRST_RESULT_TRANSACTION
    )

    with pytest.raises(DatabaseUnavailableError):
        await harness.runner.run(JOB)

    assert harness.metrics.names() == (
        MetricName.AI_SERVICE_UNAVAILABLE,
        MetricName.AI_SERVICE_UNAVAILABLE,
    )


@pytest.mark.anyio
async def test_a_failed_pseudonymization_whose_commit_fails_records_no_metric() -> None:
    harness = build_harness(
        pseudonymizer=FakePseudonymizer(failure=DetectorError()), first_failing_commit=1
    )

    with pytest.raises(DatabaseUnavailableError):
        await harness.runner.run(JOB)

    assert harness.metrics.readings == []


@pytest.mark.anyio
async def test_a_job_out_of_attempts_whose_commit_fails_counts_only_the_lease_expiration() -> None:
    claim = ClaimedJob(SUGGESTION_ID, TICKET_ID, attempt_number=QUEUE_SETTINGS.max_attempts + 1)
    harness = build_harness(attempt_number=claim.attempt_number, first_failing_commit=1)

    with pytest.raises(DatabaseUnavailableError):
        await harness.runner.run(claim)

    assert harness.metrics.names() == (MetricName.SUGGESTION_JOB_LEASE_EXPIRATIONS,)


@pytest.mark.anyio
async def test_a_result_discarded_after_a_new_suggestion_records_no_outcome() -> None:
    harness = build_harness(
        ai_service=SupersedingAiService(
            analysis_result=AiServiceContractError(), draft_result=received_draft()
        )
    )

    await harness.runner.run(JOB)

    assert harness.metrics.names() == (MetricName.AI_SERVICE_UNAVAILABLE,)
