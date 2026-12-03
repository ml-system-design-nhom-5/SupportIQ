"""A harness of `SuggestionJobRunner` with a fake of every port, over one running job."""

from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field, replace

from app.commerce import OrderId
from app.platform import DatabaseUnavailableError, Transaction
from app.suggestions import (
    ClaimedJob,
    IntentLabel,
    JobRunnerPorts,
    JobState,
    JobStores,
    MessagePseudonymizer,
    QueueSettings,
    ReceivedAnalysis,
    ReceivedDraftOutcome,
    SuggestionJobRunner,
    SuggestionRequest,
    TicketForSuggestion,
    TicketMessage,
)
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
from tests.unit.pseudonymization.fakes import CUSTOMER_ID, REFERENCES
from tests.unit.suggestions.builders import (
    ANALYSIS_BODY,
    DRAFT_BODY,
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
OWN_ANALYSIS_BODY = '{"analysis": "from createAnalysis"}'
# The job runs this long after its suggestion was created.
RUN_AFTER_MS = 7_000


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
