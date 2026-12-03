"""Tests of `SuggestionJobRunner` with fakes of every port (backend ticket workflow design).

The guardrail tests of TEST-26 are here: no call to ai-service when pseudonymization fails
(SEC-36), and no seeded personal value in any request to ai-service (FR-09, NFR-06).
"""

from dataclasses import dataclass, field, replace

import pytest

from app.audit import AuditEventType
from app.commerce import Money, Order, OrderId, OrderLine, ProductId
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
    SuggestionTrigger,
    TicketForSuggestion,
    TicketMessage,
)
from app.suggestions.adapters.ai_service_payloads import to_request_body
from tests.unit.audit.fakes import FakeAuditLog
from tests.unit.commerce.fakes import FakeCommerceGateway, build_order
from tests.unit.platform.fakes import (
    FAKE_CLOCK_START,
    FakeClock,
    FakeTransactionRunner,
    FixedTraceContext,
    RecordingEventRecorder,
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
    trigger: SuggestionTrigger | None = None,
    orders: tuple[Order, ...] | None = None,
) -> Harness:
    data = seed_running_job(attempt_number, intent_override, trigger)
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
    runner = SuggestionJobRunner(
        FakeTransactionRunner(build_job_stores(data, links, audit, orders)),
        JobRunnerPorts(
            pseudonymizer=pseudonymizer or FakePseudonymizer({"Lan Tran": "[NAME_1]"}),
            ai_service=service,
            clock=FakeClock(),
            ids=SequentialIdGenerator(),
            traces=FixedTraceContext(),
            events=events,
            steps=RecordingStepTracer(),
            progress=progress,
        ),
        QUEUE_SETTINGS,
    )
    return Harness(runner, data, links, service, audit, events, progress)


def seed_running_job(
    attempt_number: int,
    intent_override: IntentLabel | None,
    trigger: SuggestionTrigger | None = None,
) -> FakeSuggestionData:
    data = FakeSuggestionData()
    suggestion = build_suggestion(intent_override=intent_override)
    if trigger is not None:
        suggestion = replace(suggestion, trigger=trigger)
    data.add(suggestion, state=JobState.RUNNING)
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
    data: FakeSuggestionData,
    links: FakeTicketLinks,
    audit: FakeAuditLog,
    orders: tuple[Order, ...] | None = None,
) -> JobStores:
    stored_orders = orders if orders is not None else (build_order(REFERENCES.order_id),)
    return JobStores(
        jobs=FakeSuggestionJobStore(data),
        suggestions=FakeSuggestionStore(data),
        tickets=links,
        authority=links,
        orders=FakeCommerceGateway(orders={CUSTOMER_ID: stored_orders}),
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


@pytest.mark.anyio
async def test_orderless_general_ticket_drafts_without_order_context() -> None:
    harness = build_harness()
    harness.links.messages[TICKET_ID] = TicketMessage(
        TICKET_ID, "What warranty period applies to desk fans?", FAKE_CLOCK_START, CUSTOMER_ID, None
    )

    await harness.runner.run(JOB)

    assert statuses(harness) == {
        SuggestionPart.ANALYSIS: (PartStatus.READY, ()),
        SuggestionPart.DRAFT: (PartStatus.DRAFT_READY, ()),
    }
    assert harness.ai_service.draft_requests[0].order_context is None


@pytest.mark.anyio
async def test_order_items_payload_carries_non_identifying_product_details_only() -> None:
    base_order = build_order(REFERENCES.order_id)
    detailed = replace(
        base_order,
        lines=(
            OrderLine(
                product_id=ProductId("PRD-9991"),
                product_name="Ceramic Mug",
                quantity=2,
                image_path="/images/products/prd-9991.svg",
                unit_price=Money(120_000, "VND"),
                category="Drinkware",
            ),
        ),
    )
    harness = build_harness(orders=(detailed,))

    await harness.runner.run(JOB)

    payload = to_request_body(harness.ai_service.draft_requests[0])
    assert "Ceramic Mug" in payload
    assert "Drinkware" in payload
    assert "120000" in payload
    assert "PRD-9991" not in payload
    assert "/images/products/" not in payload


@pytest.mark.anyio
async def test_non_authority_intent_override_clears_authority_flag_and_audits() -> None:
    harness = build_harness(intent_override=PREDICTED_INTENT)
    harness.links.authority_required.add(TICKET_ID)

    await harness.runner.run(JOB)

    assert TICKET_ID not in harness.links.authority_required
    assert harness.audit.entries[-1].event_type is AuditEventType.TICKET_AUTHORITY_CHANGED
    assert harness.audit.entries[-1].data["previous_is_authority_required"] is True
    assert harness.audit.entries[-1].data["new_is_authority_required"] is False
    assert EventName.TICKET_AUTHORITY_CHANGED in harness.events.names()


@pytest.mark.anyio
async def test_sensitive_or_unavailable_intent_override_keeps_authority_flag() -> None:
    authority = build_draft_ready(reason_codes=(AiReasonCode.REQUIRES_AUTHORITY,))
    sensitive_harness = build_harness(
        intent_override=PREDICTED_INTENT,
        ai_service=FakeAiService(draft_result=received_draft(authority)),
    )
    sensitive_harness.links.authority_required.add(TICKET_ID)
    unavailable_harness = build_harness(
        intent_override=PREDICTED_INTENT, ai_service=FakeAiService()
    )
    unavailable_harness.links.authority_required.add(TICKET_ID)

    await sensitive_harness.runner.run(JOB)
    await unavailable_harness.runner.run(JOB)

    assert TICKET_ID in sensitive_harness.links.authority_required
    assert TICKET_ID in unavailable_harness.links.authority_required
    assert EventName.TICKET_AUTHORITY_CHANGED not in sensitive_harness.events.names()
    assert EventName.TICKET_AUTHORITY_CHANGED not in unavailable_harness.events.names()


@pytest.mark.parametrize(
    "trigger",
    [
        SuggestionTrigger.TICKET_CREATED,
        SuggestionTrigger.KB_VERSION_CHANGED,
        SuggestionTrigger.RETRY,
        SuggestionTrigger.RETRY_DRAFT,
    ],
)
@pytest.mark.anyio
async def test_non_override_triggers_never_clear_authority_flag(
    trigger: SuggestionTrigger,
) -> None:
    harness = build_harness(
        intent_override=PREDICTED_INTENT if trigger is SuggestionTrigger.RETRY_DRAFT else None,
        trigger=trigger,
    )
    harness.links.authority_required.add(TICKET_ID)

    await harness.runner.run(JOB)

    assert TICKET_ID in harness.links.authority_required
    assert EventName.TICKET_AUTHORITY_CHANGED not in harness.events.names()


@pytest.mark.anyio
async def test_retry_draft_calls_draft_only_with_override_and_both_without() -> None:
    with_override = build_harness(
        intent_override=PREDICTED_INTENT, trigger=SuggestionTrigger.RETRY_DRAFT
    )
    without_override = build_harness(trigger=SuggestionTrigger.RETRY_DRAFT)

    await with_override.runner.run(JOB)
    await without_override.runner.run(JOB)

    assert len(with_override.ai_service.analysis_requests) == 0
    assert len(with_override.ai_service.draft_requests) == 1
    assert len(without_override.ai_service.analysis_requests) == 1
    assert len(without_override.ai_service.draft_requests) == 1
