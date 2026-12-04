"""The claim loop of one replica (ADR-0011, Suggestion job queue; ARCH-41).

While a slot is free, the loop claims the oldest claimable job in one statement and runs it.
It runs two kinds of job with the same slots, lease, and attempts: suggestion jobs first,
because staff wait for their drafts, then the deferred judgments of drafts that staff can
already read (ADR-0043, statement 3).
When nothing is claimable, it sleeps `suggestion_queue_poll_ms`, or less when a use case of
this replica wakes it after a commit. The wake-up holds no state: a lost one only delays the
job until the next poll. Nothing re-queues jobs at startup: an expired lease recovers the jobs
of a stopped replica.
"""

import asyncio
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import timedelta
from typing import Protocol, assert_never

from app.platform import (
    Clock,
    EventName,
    EventRecorder,
    TransactionRunner,
)
from app.suggestions.domain import (
    ClaimedJob,
    JobKind,
    QueueSettings,
    SuggestionId,
    SuggestionJobStore,
    SuggestionTicketId,
)


class JobRunner(Protocol):
    """Run one claimed job to its end; `SuggestionJobRunner` is the one of the replicas."""

    async def run(self, job: ClaimedJob) -> None: ...


@dataclass(frozen=True, slots=True)
class JobDispatcher:
    """Run each claimed job with the runner of its kind.

    Attributes:
        suggestions: Runs suggestion jobs.
        judgments: Runs the deferred judgments of drafts.
    """

    suggestions: JobRunner
    judgments: JobRunner

    async def run(self, job: ClaimedJob) -> None:
        """Run the job with the runner of its kind."""
        match job.kind:
            case JobKind.SUGGESTION:
                await self.suggestions.run(job)
            case JobKind.JUDGMENT:
                await self.judgments.run(job)
            case _:
                assert_never(job.kind)


@dataclass(frozen=True, slots=True)
class _RunningJob:
    ticket_id: SuggestionTicketId
    task: asyncio.Task[None]


class ClaimLoop:
    """Claim and run suggestion jobs with a fixed number of slots, until stopped."""

    def __init__(
        self,
        transactions: TransactionRunner[SuggestionJobStore],
        runner: JobRunner,
        settings: QueueSettings,
        clock: Clock,
        events: EventRecorder,
    ) -> None:
        """Keep the dependencies.

        Args:
            transactions: Opens the claim transactions.
            runner: Runs one claimed job.
            settings: The queue settings.
            clock: The clock, for leases and the poll interval.
            events: Where events are recorded.
        """
        self._transactions = transactions
        self._runner = runner
        self._settings = settings
        self._clock = clock
        self._events = events
        self._wake_up = asyncio.Event()
        self._stop = asyncio.Event()
        self._running: dict[tuple[JobKind, SuggestionId], _RunningJob] = {}

    def notify_new_suggestion(
        self, ticket_id: SuggestionTicketId, suggestion_id: SuggestionId
    ) -> None:
        """Wake the loop and cancel the running calls of the ticket's older suggestions.

        A call that cannot be stopped finishes, and the job runner discards its result.

        Args:
            ticket_id: The ticket.
            suggestion_id: Its new current suggestion, committed already.
        """
        for (_kind, running_id), running in tuple(self._running.items()):
            if running.ticket_id == ticket_id and running_id != suggestion_id:
                running.task.cancel()
                self._events.record(
                    EventName.SUGGESTION_PART_CANCELLED,
                    ticket_id=ticket_id,
                    suggestion_id=running_id,
                )
        self._wake_up.set()

    def stop(self) -> None:
        """Ask the loop to end; running jobs are cancelled and their leases recover them."""
        self._stop.set()
        self._wake_up.set()

    async def run(self) -> None:
        """Claim and run jobs until `stop` is called.

        Every failure inside the loop is logged once, and the loop goes on (LOG-17).
        """
        async with asyncio.TaskGroup() as group:
            while not self._stop.is_set():
                job = await self._claim() if self._has_free_slot() else None
                if job is None:
                    await wait_for_wake_up(self._clock, self._settings.poll_ms, self._wake_up)
                    continue
                self._keep_running(job, group.create_task(self._run_job(job)))
            for running in self._running.values():
                running.task.cancel()

    def _keep_running(self, job: ClaimedJob, task: asyncio.Task[None]) -> None:
        # A job claimed again after its lease expired may still run its earlier attempt here;
        # that attempt can store nothing any more (ADR-0011, item 4), so it is cancelled.
        earlier = self._running.get(_key(job))
        if earlier is not None:
            earlier.task.cancel()
        self._running[_key(job)] = _RunningJob(job.ticket_id, task)

    def _has_free_slot(self) -> bool:
        return len(self._running) < self._settings.workers_per_replica

    async def _claim(self) -> ClaimedJob | None:
        now = self._clock.now()
        try:
            async with self._transactions.begin() as transaction:
                lease_expires_at = now + timedelta(milliseconds=self._settings.lease_ms)
                job = await transaction.stores.claim_next(now, lease_expires_at)
                if job is None:
                    job = await transaction.stores.claim_next_judgment(now, lease_expires_at)
                await transaction.commit()
        except Exception as error:
            # Any failure of a claim is logged once and the loop polls again, so the loop
            # never ends while the replica looks ready (backend ticket workflow design,
            # Suggestions and the job queue, item 9).
            self._events.record(EventName.SUGGESTION_JOB_FAILED, error_type=type(error).__name__)
            return None
        if job is not None:
            self._events.record(
                EventName.SUGGESTION_JOB_CLAIMED,
                ticket_id=job.ticket_id,
                suggestion_id=job.suggestion_id,
                attempt_number=job.attempt_number,
            )
        return job

    async def _run_job(self, job: ClaimedJob) -> None:
        # The top-level runner of a job: it logs every failure once, and the job waits for its
        # lease, so the loop stays alive (PY-21, LOG-17).
        try:
            await self._runner.run(job)
        except* Exception as failures:
            # The calls of a job run in a task group, so its errors arrive grouped; each is
            # logged with its own type (LOG-17).
            for error in _leaf_errors(failures):
                self._events.record(
                    EventName.SUGGESTION_JOB_FAILED,
                    ticket_id=job.ticket_id,
                    suggestion_id=job.suggestion_id,
                    error_type=type(error).__name__,
                )
        finally:
            running = self._running.get(_key(job))
            if running is not None and running.task is asyncio.current_task():
                del self._running[_key(job)]
            self._wake_up.set()


async def wait_for_wake_up(clock: Clock, duration_ms: int, wake_up: asyncio.Event) -> None:
    """Sleep for the duration, or less when the event is set, then clear the event.

    Args:
        clock: The clock that sleeps.
        duration_ms: The longest wait, in milliseconds.
        wake_up: The in-process wake-up after a commit.
    """
    async with asyncio.TaskGroup() as group:
        sleep = group.create_task(clock.sleep(duration_ms))
        woken = group.create_task(wake_up.wait())
        await asyncio.wait((sleep, woken), return_when=asyncio.FIRST_COMPLETED)
        sleep.cancel()
        woken.cancel()
    wake_up.clear()


def _key(job: ClaimedJob) -> tuple[JobKind, SuggestionId]:
    # A suggestion job and the judgment of its draft are two jobs of one suggestion.
    return (job.kind, job.suggestion_id)


def _leaf_errors(group: BaseExceptionGroup[Exception]) -> Iterator[Exception]:
    for error in group.exceptions:
        if isinstance(error, BaseExceptionGroup):
            yield from _leaf_errors(error)
        else:
            yield error
