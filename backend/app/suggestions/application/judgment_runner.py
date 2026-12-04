"""Run one claimed judgment job: the deferred judgment of a ready draft (ADR-0043).

The job sends `createDraftJudgment` with the request that the suggestion stored, which is
pseudonymized, and with the draft as `ai-service` returned it, with placeholders, so no restored
text leaves backend (SEC-36). No transaction stays open while backend waits for ai-service.
The verdict is stored in its own transaction, which first locks the ticket and the job and
checks that the attempt is still current (ERR-22); a judgment whose suggestion is no longer the
ticket's current one is cancelled instead. A timeout, a connection error, or a `5xx` leaves the
job to its lease, so the next claim repeats it, until the last attempt ends it `unavailable`; a
`422`, any other `4xx`, or an answer outside the contract ends it `unavailable` at once. Events
are recorded only after the commit, and none holds a text (LOG-29).
"""

from dataclasses import dataclass

from app.platform import (
    MILLISECONDS_PER_SECOND,
    AiServiceMetrics,
    Clock,
    EventName,
    EventRecorder,
    SpanName,
    StepTracer,
    TransactionRunner,
)
from app.suggestions.application.ai_service_failures import (
    AiServiceOperation,
    record_ai_service_failure,
)
from app.suggestions.application.job_runner import JobStores
from app.suggestions.domain import (
    AiService,
    AiServiceContractError,
    AiServiceRequestRefusedError,
    AiServiceUnavailableError,
    ClaimedJob,
    JudgmentCompletion,
    JudgmentEndCause,
    JudgmentRequest,
    JudgmentStatus,
    ProgressNotifier,
    QueueSettings,
    ReceivedJudgment,
    Suggestion,
    build_ended_completion,
    build_judgment_request,
    build_verdict_completion,
)


@dataclass(frozen=True, slots=True)
class JudgmentRunnerPorts:
    """The ports of the judgment runner besides its transactions.

    Attributes:
        ai_service: The client of `createDraftJudgment`.
        ai_service_metrics: Where each failed call is counted.
        steps: Runs the job in its span, in the trace of its suggestion.
        progress: The suggestion progress streams of this replica.
    """

    ai_service: AiService
    clock: Clock
    events: EventRecorder
    ai_service_metrics: AiServiceMetrics
    steps: StepTracer
    progress: ProgressNotifier


@dataclass(frozen=True, slots=True, repr=False)
class _JudgmentInput:
    suggestion: Suggestion
    request: JudgmentRequest | None
    is_current: bool


class DraftJudgmentRunner:
    """Ask ai-service for the verdict of a deferred draft and store it once."""

    def __init__(
        self,
        transactions: TransactionRunner[JobStores],
        ports: JudgmentRunnerPorts,
        settings: QueueSettings,
    ) -> None:
        """Keep the dependencies.

        Args:
            transactions: Opens the transactions of a job.
            ports: The ports besides the stores.
            settings: The queue settings, for the attempt limit.
        """
        self._transactions = transactions
        self._ports = ports
        self._settings = settings

    async def run(self, job: ClaimedJob) -> None:
        """Run a judgment job to its end, or leave it to its lease.

        Raises:
            DatabaseUnavailableError: A storage error; the job is claimed again after its
                lease.
        """
        judgment_input = await self._load_input(job)
        if judgment_input is None:
            return
        with self._ports.steps.background_step(
            SpanName.RUN_JUDGMENT_JOB, judgment_input.suggestion.trace_id
        ):
            self._ports.steps.record_ticket(job.ticket_id)
            await self._run_claimed(job, judgment_input)

    async def _run_claimed(self, job: ClaimedJob, judgment_input: _JudgmentInput) -> None:
        if not judgment_input.is_current:
            await self._end(job, JudgmentStatus.CANCELLED, cause=None)
            return
        if job.attempt_number > self._settings.max_attempts:
            await self._end(job, JudgmentStatus.UNAVAILABLE, JudgmentEndCause.ATTEMPTS_EXHAUSTED)
            return
        if judgment_input.request is None:
            await self._end(job, JudgmentStatus.UNAVAILABLE, JudgmentEndCause.INPUT_MISSING)
            return
        received = await self._judge(job, judgment_input.request)
        if isinstance(received, ReceivedJudgment):
            await self._store_verdict(job, judgment_input.suggestion, received)
        elif received is not None:
            await self._end(job, JudgmentStatus.UNAVAILABLE, received)

    async def _load_input(self, job: ClaimedJob) -> _JudgmentInput | None:
        async with self._transactions.begin() as transaction:
            stores = transaction.stores
            suggestion = await stores.suggestions.load_suggestion(job.suggestion_id)
            if suggestion is None:
                return None
            ticket = await stores.tickets.read_ticket(job.ticket_id)
            stored_request = await stores.jobs.load_request(job.suggestion_id)
        draft = suggestion.ready_draft
        request = (
            None
            if stored_request is None or draft is None
            else build_judgment_request(stored_request, draft)
        )
        is_current = ticket is not None and ticket.current_suggestion_id == job.suggestion_id
        return _JudgmentInput(suggestion, request, is_current)

    async def _judge(
        self, job: ClaimedJob, request: JudgmentRequest
    ) -> ReceivedJudgment | JudgmentEndCause | None:
        # Returns the verdict, the cause that ends the judgment now, or None when a later
        # attempt repeats the call.
        with self._ports.steps.step(SpanName.CALL_AI_SERVICE):
            self._ports.steps.record_ai_service_endpoint(AiServiceOperation.CREATE_DRAFT_JUDGMENT)
            try:
                received = await self._ports.ai_service.judge(request)
            except AiServiceRequestRefusedError:
                # A release mismatch or an unknown citation: handled input, which a repeat
                # would get again, so it ends the judgment and is no defect (ADR-0043).
                return JudgmentEndCause.REQUEST_REFUSED
            except AiServiceContractError as error:
                self._record_call_failure(job, error)
                return JudgmentEndCause.CONTRACT_VIOLATED
            except AiServiceUnavailableError as error:
                self._record_call_failure(job, error)
                if job.attempt_number >= self._settings.max_attempts:
                    return JudgmentEndCause.AI_SERVICE_UNAVAILABLE
                return None
        self._ports.events.record(
            EventName.AI_SERVICE_CALLED,
            ticket_id=job.ticket_id,
            suggestion_id=job.suggestion_id,
            ai_service_operation=AiServiceOperation.CREATE_DRAFT_JUDGMENT.value,
        )
        return received

    async def _store_verdict(
        self, job: ClaimedJob, suggestion: Suggestion, received: ReceivedJudgment
    ) -> None:
        completion = build_verdict_completion(received, self._ports.clock.now())
        status = await self._complete(job, completion)
        if status is None or status is JudgmentStatus.CANCELLED:
            return
        judgment = suggestion.judgment
        wait_ms = (
            0
            if judgment is None
            else int(
                (completion.completed_at - judgment.created_at).total_seconds()
                * MILLISECONDS_PER_SECOND
            )
        )
        self._ports.events.record(
            EventName.JUDGMENT_COMPLETED,
            ticket_id=job.ticket_id,
            suggestion_id=job.suggestion_id,
            judgment_status=status.value,
            wait_ms=wait_ms,
        )

    async def _end(
        self, job: ClaimedJob, status: JudgmentStatus, cause: JudgmentEndCause | None
    ) -> None:
        stored = await self._complete(job, build_ended_completion(status, self._ports.clock.now()))
        if stored is JudgmentStatus.UNAVAILABLE and cause is not None:
            self._ports.events.record(
                EventName.JUDGMENT_UNAVAILABLE,
                ticket_id=job.ticket_id,
                suggestion_id=job.suggestion_id,
                judgment_end_cause=cause.value,
                attempt_number=job.attempt_number,
            )

    async def _complete(
        self, job: ClaimedJob, completion: JudgmentCompletion
    ) -> JudgmentStatus | None:
        # Returns the status that this attempt stored, or None when it stored nothing.
        async with self._transactions.begin() as transaction:
            stores = transaction.stores
            # The ticket row first, as every ticket action locks it first (job runner).
            ticket = await stores.tickets.lock_ticket(job.ticket_id)
            locked_job = await stores.jobs.lock_judgment(job.suggestion_id)
            if ticket is None or locked_job is None or not locked_job.is_held_by(job):
                return None
            status = completion.status
            if ticket.current_suggestion_id != job.suggestion_id:
                # A newer suggestion became current since the call: the verdict changes
                # nothing in the console, so the judgment ends cancelled (ADR-0043, Flow).
                completion = build_ended_completion(
                    JudgmentStatus.CANCELLED, completion.completed_at
                )
                status = JudgmentStatus.CANCELLED
            if not await stores.jobs.complete_judgment(job.suggestion_id, completion):
                return None
            await transaction.commit()
        self._ports.progress.notify_progress(job.ticket_id)
        return status

    def _record_call_failure(self, job: ClaimedJob, error: AiServiceUnavailableError) -> None:
        record_ai_service_failure(
            self._ports.events,
            self._ports.ai_service_metrics,
            AiServiceOperation.CREATE_DRAFT_JUDGMENT,
            error,
            ticket_id=job.ticket_id,
            suggestion_id=job.suggestion_id,
        )
