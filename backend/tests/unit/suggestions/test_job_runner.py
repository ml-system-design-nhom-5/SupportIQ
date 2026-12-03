"""Tests of `SuggestionJobRunner` with fakes of every port (backend ticket workflow design).

The guardrail tests of TEST-26 are here: no call to ai-service when pseudonymization fails
(SEC-36), and no seeded personal value in any request to ai-service (FR-09, NFR-06).
"""

from dataclasses import replace

import pytest

from app.audit import AuditEventType
from app.platform import EventName
from app.pseudonymization import (
    DetectorError,
    KnownValueDetector,
    LiteralPlaceholderDetector,
    PatternDetector,
    PseudonymizationPorts,
    PseudonymizationStores,
    PseudonymizeMessage,
)
from app.suggestions import (
    AiReasonCode,
    AiServiceContractError,
    ClaimedJob,
    Draft,
    JobState,
    OrderContextCitation,
    OrderContextField,
    PartStatus,
    ReceivedAnalysis,
    SuggestionPart,
    TicketForSuggestion,
)
from app.suggestions.adapters.ai_service_payloads import to_request_body
from tests.unit.audit.fakes import FakeAuditLog
from tests.unit.platform.fakes import (
    FAKE_CLOCK_START,
    FakeClock,
    FakeTransactionRunner,
    FixedTraceContext,
    RecordingEventRecorder,
    RecordingMetricRecorder,
    RecordingStepTracer,
    SequentialIdGenerator,
)
from tests.unit.pseudonymization.fakes import (
    CONTACT,
    REFERENCES,
    FakeCustomerRecords,
    FakePseudonymMapStore,
)
from tests.unit.suggestions.builders import (
    ANALYSIS_BODY,
    DRAFT_BODY,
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
    Harness,
    SupersedingAiService,
    build_harness,
)

BOTH_CALLS = 2
SEEDED_VALUES = (
    CONTACT.display_name,
    *CONTACT.display_name.split(),
    CONTACT.email,
    CONTACT.phone,
    REFERENCES.order_id,
    REFERENCES.tracking_code,
    REFERENCES.transaction_id,
    REFERENCES.shipping_address,
)


def statuses(harness: Harness) -> dict[SuggestionPart, tuple[PartStatus, tuple[AiReasonCode, ...]]]:
    return {
        completion.part: (completion.status, completion.reason_codes)
        for completion in harness.data.completions
    }


def real_pseudonymizer() -> PseudonymizeMessage:
    stores = PseudonymizationStores(FakePseudonymMapStore(), FakeCustomerRecords(), FakeAuditLog())
    return PseudonymizeMessage(
        FakeTransactionRunner(stores),
        PseudonymizationPorts(
            detectors=(LiteralPlaceholderDetector(), KnownValueDetector(), PatternDetector()),
            clock=FakeClock(),
            ids=SequentialIdGenerator(),
            traces=FixedTraceContext(),
            events=RecordingEventRecorder(),
            pseudonymization_metrics=RecordingMetricRecorder(),
            steps=RecordingStepTracer(),
        ),
    )


@pytest.mark.anyio
async def test_a_draft_that_cites_an_order_field_not_sent_makes_the_draft_unavailable() -> None:
    ready = build_draft_ready()
    citing_refund = replace(
        ready,
        draft=Draft(
            ready.draft.segments, (OrderContextCitation("c1", OrderContextField.REFUND_STATUS),)
        ),
    )
    harness = build_harness(
        ai_service=FakeAiService(
            analysis_result=ReceivedAnalysis(build_analysis(), OWN_ANALYSIS_BODY),
            draft_result=received_draft(citing_refund),
        )
    )

    await harness.runner.run(JOB)

    assert statuses(harness) == {
        SuggestionPart.ANALYSIS: (PartStatus.READY, ()),
        SuggestionPart.DRAFT: (PartStatus.UNAVAILABLE, (AiReasonCode.AI_SERVICE_UNAVAILABLE,)),
    }
    assert EventName.AI_SERVICE_CONTRACT_VIOLATED in harness.events.names()


@pytest.mark.anyio
async def test_a_failed_pseudonymization_sends_nothing_and_ends_both_parts() -> None:
    harness = build_harness(pseudonymizer=FakePseudonymizer(failure=DetectorError()))

    await harness.runner.run(JOB)

    assert harness.ai_service.requests == ()
    assert statuses(harness) == {
        SuggestionPart.ANALYSIS: (PartStatus.UNAVAILABLE, (AiReasonCode.PSEUDONYMIZATION_FAILED,)),
        SuggestionPart.DRAFT: (PartStatus.UNAVAILABLE, (AiReasonCode.PSEUDONYMIZATION_FAILED,)),
    }
    assert harness.data.jobs[SUGGESTION_ID].state is JobState.DONE


@pytest.mark.anyio
@pytest.mark.parametrize("seeded_value", SEEDED_VALUES)
async def test_no_seeded_personal_value_reaches_a_request_to_ai_service(seeded_value: str) -> None:
    harness = build_harness(pseudonymizer=real_pseudonymizer())

    await harness.runner.run(JOB)

    bodies = [to_request_body(request) for request in harness.ai_service.requests]
    assert len(bodies) == BOTH_CALLS
    assert all(seeded_value not in body for body in bodies)


@pytest.mark.anyio
async def test_a_job_stores_the_analysis_and_the_draft_and_ends() -> None:
    harness = build_harness()

    await harness.runner.run(JOB)

    assert statuses(harness) == {
        SuggestionPart.ANALYSIS: (PartStatus.READY, ()),
        SuggestionPart.DRAFT: (PartStatus.DRAFT_READY, ()),
    }
    assert harness.data.completions[0].result_body == OWN_ANALYSIS_BODY
    assert harness.data.jobs[SUGGESTION_ID].state is JobState.DONE
    assert [entry.event_type for entry in harness.audit.entries] == [
        AuditEventType.SUGGESTION_PART_COMPLETED,
        AuditEventType.SUGGESTION_PART_COMPLETED,
    ]


@pytest.mark.anyio
async def test_each_stored_result_wakes_the_streams_of_its_ticket() -> None:
    harness = build_harness()

    await harness.runner.run(JOB)

    assert harness.progress.ticket_ids == [TICKET_ID, TICKET_ID]


@pytest.mark.anyio
async def test_the_request_uses_the_pseudonymized_text_and_the_tickets_creation_time() -> None:
    harness = build_harness()

    await harness.runner.run(JOB)

    (request,) = harness.ai_service.draft_requests
    assert request.message.startswith("I am [NAME_1]")
    assert request.as_of == FAKE_CLOCK_START
    assert request.intent_override is None
    assert harness.data.requests[SUGGESTION_ID] == request


@pytest.mark.anyio
async def test_a_draft_that_requires_authority_sets_the_flag_in_the_same_transaction() -> None:
    authority = (AiReasonCode.REQUIRES_AUTHORITY,)
    outcome = build_draft_ready(reason_codes=authority)
    harness = build_harness(
        ai_service=FakeAiService(
            analysis_result=AiServiceContractError(), draft_result=received_draft(outcome)
        )
    )
    harness.data.state_by_body[DRAFT_BODY] = outcome

    await harness.runner.run(JOB)

    assert harness.links.authority_required == {TICKET_ID}


@pytest.mark.anyio
async def test_a_failed_analysis_call_takes_the_analysis_of_the_draft() -> None:
    harness = build_harness(
        ai_service=FakeAiService(
            analysis_result=AiServiceContractError(), draft_result=received_draft()
        )
    )

    await harness.runner.run(JOB)

    analysis = next(c for c in harness.data.completions if c.part is SuggestionPart.ANALYSIS)
    assert analysis.status is PartStatus.READY
    assert analysis.result_body == ANALYSIS_BODY
    assert EventName.AI_SERVICE_CONTRACT_VIOLATED in harness.events.names()


@pytest.mark.anyio
async def test_both_calls_failing_end_both_parts_unavailable() -> None:
    harness = build_harness(ai_service=FakeAiService())

    await harness.runner.run(JOB)

    assert statuses(harness) == {
        SuggestionPart.ANALYSIS: (PartStatus.UNAVAILABLE, (AiReasonCode.AI_SERVICE_UNAVAILABLE,)),
        SuggestionPart.DRAFT: (PartStatus.UNAVAILABLE, (AiReasonCode.AI_SERVICE_UNAVAILABLE,)),
    }
    assert EventName.TICKET_MANUAL_HANDLING_STARTED in harness.events.names()


@pytest.mark.anyio
async def test_a_failed_draft_after_a_ready_analysis_keeps_the_analysis() -> None:
    harness = build_harness(
        ai_service=FakeAiService(
            analysis_result=ReceivedAnalysis(build_analysis(), OWN_ANALYSIS_BODY)
        )
    )

    await harness.runner.run(JOB)

    assert statuses(harness) == {
        SuggestionPart.ANALYSIS: (PartStatus.READY, ()),
        SuggestionPart.DRAFT: (PartStatus.UNAVAILABLE, (AiReasonCode.AI_SERVICE_UNAVAILABLE,)),
    }


@pytest.mark.anyio
async def test_an_intent_override_calls_only_the_draft_with_the_chosen_intent() -> None:
    harness = build_harness(intent_override=PREDICTED_INTENT)

    await harness.runner.run(JOB)

    assert harness.ai_service.analysis_requests == []
    (request,) = harness.ai_service.draft_requests
    assert request.intent_override is PREDICTED_INTENT


@pytest.mark.anyio
async def test_a_superseded_suggestion_ends_its_job_without_a_call() -> None:
    harness = build_harness()
    harness.links.tickets[TICKET_ID] = TicketForSuggestion(None, True, True, "open")

    await harness.runner.run(JOB)

    assert harness.ai_service.requests == ()
    assert harness.data.completions == []
    assert harness.data.jobs[SUGGESTION_ID].state is JobState.DONE


@pytest.mark.anyio
async def test_a_result_that_arrives_after_the_suggestion_was_superseded_is_discarded() -> None:
    harness = build_harness(
        ai_service=SupersedingAiService(
            analysis_result=AiServiceContractError(), draft_result=received_draft()
        )
    )

    await harness.runner.run(JOB)

    assert harness.data.completions == []


@pytest.mark.anyio
async def test_an_older_attempt_stores_nothing_and_calls_nothing() -> None:
    harness = build_harness(attempt_number=2)

    await harness.runner.run(JOB)

    assert harness.ai_service.requests == ()
    assert harness.data.completions == []


@pytest.mark.anyio
async def test_a_job_out_of_attempts_ends_unavailable_without_a_call() -> None:
    claim = ClaimedJob(SUGGESTION_ID, TICKET_ID, attempt_number=QUEUE_SETTINGS.max_attempts + 1)
    harness = build_harness(attempt_number=claim.attempt_number)

    await harness.runner.run(claim)

    assert harness.ai_service.requests == ()
    assert statuses(harness)[SuggestionPart.DRAFT] == (
        PartStatus.UNAVAILABLE,
        (AiReasonCode.AI_SERVICE_UNAVAILABLE,),
    )
    assert EventName.SUGGESTION_JOB_LEASE_EXPIRED in harness.events.names()


@pytest.mark.anyio
async def test_the_analysis_part_is_stored_once_even_when_the_draft_repeats_it() -> None:
    harness = build_harness()

    await harness.runner.run(JOB)

    parts = [completion.part for completion in harness.data.completions]
    assert parts.count(SuggestionPart.ANALYSIS) == 1
