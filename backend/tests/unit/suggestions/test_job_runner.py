"""Tests of `SuggestionJobRunner` with fakes of every port (backend ticket workflow design).

The guardrail tests of TEST-26 are here: no call to ai-service when pseudonymization fails
(SEC-36), and no seeded personal value in any request to ai-service (FR-09, NFR-06).
"""

from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field, replace

import pytest

from app.audit import AuditEventType
from app.commerce import OrderId
from app.platform import (
    DatabaseUnavailableError,
    EventName,
    MetricName,
    Transaction,
)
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
    IntentLabel,
    JobRunnerPorts,
    JobState,
    JobStores,
    MessagePseudonymizer,
    OrderContextCitation,
    OrderContextField,
    PartStatus,
    QueueSettings,
    ReceivedAnalysis,
    ReceivedDraftOutcome,
    SuggestionJobRunner,
    SuggestionPart,
    SuggestionRequest,
    TicketForSuggestion,
    TicketMessage,
)
from app.suggestions.adapters.ai_service_payloads import to_request_body
from app.suggestions.domain import LlmUsage, MaskCounts
from tests.unit.audit.fakes import FakeAuditLog
from tests.unit.commerce.fakes import FakeCommerceGateway, build_order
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
    CUSTOMER_ID,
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
    build_suggestion,
    received_draft,
)
from tests.unit.suggestions.fakes import (
    FakeAiService,
    FakePseudonymizer,
    FakeSuggestionData,
    FakeSuggestionJobStore,
    FakeSuggestionStore,
    FakeTicketLinks,
    RecordingProgressNotifier,
)

QUEUE_SETTINGS = QueueSettings(workers_per_replica=5, lease_ms=15_000, max_attempts=3, poll_ms=500)
JOB = ClaimedJob(SUGGESTION_ID, TICKET_ID, attempt_number=1)
# Every value that backend holds for the ticket, the parts of the name alone included.
MESSAGE = (
    "I am Lan Tran: Lan for short, Tran in the shop. Order ORD-20901 went out with "
    "TRK-0000020901 after payment TXN-00020901, to 12 Example Street, Ba Dinh, Hanoi. "
    "Mail lan.tran@example.test or call +84 90 111 0001."
)
BOTH_CALLS = 2
OWN_ANALYSIS_BODY = '{"analysis": "from createAnalysis"}'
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
# The job runs this long after its suggestion was created.
RUN_AFTER_MS = 7_000
LLM_USAGE = LlmUsage(input_token_count=1_200, output_token_count=300, cost_micro_usd=450)
MASKS = MaskCounts(email=1, phone=0, card=2)
# The transactions of a job, in order: the input, the request, then each stored result.
FIRST_RESULT_TRANSACTION = 3


@dataclass(slots=True)
class Harness:
    """The runner with its fakes."""

    runner: SuggestionJobRunner
    data: FakeSuggestionData
    links: FakeTicketLinks
    ai_service: FakeAiService
    audit: FakeAuditLog
    events: RecordingEventRecorder
    progress: RecordingProgressNotifier
    metrics: RecordingMetricRecorder


@dataclass(slots=True)
class CommitFailingFrom:
    """Open transactions whose commit fails from the nth transaction on, counted from 1."""

    healthy: FakeTransactionRunner[JobStores]
    failing: FakeTransactionRunner[JobStores]
    first_failing: int
    begin_count: int = 0

    def begin(self) -> AbstractAsyncContextManager[Transaction[JobStores]]:
        """Open the next transaction, from the failing runner once its turn came."""
        self.begin_count += 1
        if self.begin_count >= self.first_failing:
            return self.failing.begin()
        return self.healthy.begin()


@dataclass(slots=True)
class SupersedingAiService(FakeAiService):
    """An ai-service whose draft call returns after a new suggestion became current."""

    links: FakeTicketLinks = field(default_factory=FakeTicketLinks)

    async def draft(self, request: SuggestionRequest) -> ReceivedDraftOutcome:
        """Supersede the suggestion, then answer."""
        ticket = self.links.tickets[TICKET_ID]
        self.links.tickets[TICKET_ID] = replace(ticket, current_suggestion_id=None)
        return await FakeAiService.draft(self, request)


def build_harness(
    *,
    ai_service: FakeAiService | None = None,
    pseudonymizer: MessagePseudonymizer | None = None,
    attempt_number: int = 1,
    intent_override: IntentLabel | None = None,
    first_failing_commit: int | None = None,
) -> Harness:
    data = seed_running_job(attempt_number, intent_override)
    links = FakeTicketLinks(
        tickets={TICKET_ID: TicketForSuggestion(SUGGESTION_ID, True, True, "open")},
        messages={
            TICKET_ID: TicketMessage(
                TICKET_ID, MESSAGE, FAKE_CLOCK_START, CUSTOMER_ID, OrderId(REFERENCES.order_id)
            )
        },
    )
    service = ai_service or FakeAiService(
        analysis_result=ReceivedAnalysis(build_analysis(), OWN_ANALYSIS_BODY),
        draft_result=received_draft(),
    )
    if isinstance(service, SupersedingAiService):
        service.links = links
    audit = FakeAuditLog()
    events = RecordingEventRecorder()
    progress = RecordingProgressNotifier()
    metrics = RecordingMetricRecorder()
    clock = FakeClock()
    clock.advance(RUN_AFTER_MS)
    runner = SuggestionJobRunner(
        build_transactions(build_job_stores(data, links, audit), first_failing_commit),
        JobRunnerPorts(
            pseudonymizer=pseudonymizer or FakePseudonymizer({"Lan Tran": "[NAME_1]"}),
            ai_service=service,
            clock=clock,
            ids=SequentialIdGenerator(),
            traces=FixedTraceContext(),
            events=events,
            suggestion_metrics=metrics,
            ai_service_metrics=metrics,
            job_metrics=metrics,
            steps=RecordingStepTracer(),
            progress=progress,
        ),
        QUEUE_SETTINGS,
    )
    return Harness(runner, data, links, service, audit, events, progress, metrics)


def build_transactions(
    stores: JobStores, first_failing_commit: int | None
) -> FakeTransactionRunner[JobStores] | CommitFailingFrom:
    if first_failing_commit is None:
        return FakeTransactionRunner(stores)
    return CommitFailingFrom(
        FakeTransactionRunner(stores),
        FakeTransactionRunner(stores, commit_failure=DatabaseUnavailableError()),
        first_failing_commit,
    )


def seed_running_job(
    attempt_number: int, intent_override: IntentLabel | None
) -> FakeSuggestionData:
    data = FakeSuggestionData()
    data.add(build_suggestion(intent_override=intent_override), state=JobState.RUNNING)
    data.jobs[SUGGESTION_ID].attempt_number = attempt_number
    data.state_by_body.update(
        {
            ANALYSIS_BODY: build_analysis(),
            OWN_ANALYSIS_BODY: build_analysis(),
            DRAFT_BODY: build_draft_ready(),
        }
    )
    return data


def build_job_stores(
    data: FakeSuggestionData, links: FakeTicketLinks, audit: FakeAuditLog
) -> JobStores:
    return JobStores(
        jobs=FakeSuggestionJobStore(data),
        suggestions=FakeSuggestionStore(data),
        tickets=links,
        authority=links,
        orders=FakeCommerceGateway(orders={CUSTOMER_ID: (build_order(REFERENCES.order_id),)}),
        audit=audit,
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
