"""Start a suggestion inside the caller's transaction (backend ticket workflow design, item 1).

Ticket creation, a view, and `createSuggestion` all start suggestions the same way: the
previous suggestion's pending parts become `cancelled` and its job ends, the new suggestion
gets two pending parts and a queued job, and it becomes the ticket's current suggestion, all
in the caller's transaction. After the commit the caller announces it, which wakes the claim
loop of this replica.
"""

from dataclasses import dataclass
from datetime import datetime

from app.accounts import AccountId
from app.platform import (
    Clock,
    EventName,
    EventRecorder,
    IdGenerator,
    SuggestionMetrics,
    TraceContext,
)
from app.suggestions.application.suggestion_metrics import DraftPartEnd, record_draft_part_end
from app.suggestions.domain import (
    IntentLabel,
    NewSuggestion,
    PartStatus,
    ProgressNotifier,
    SuggestionId,
    SuggestionQueue,
    SuggestionStore,
    SuggestionTicketId,
    SuggestionTickets,
    SuggestionTrigger,
    SupersededSuggestion,
)


@dataclass(frozen=True, slots=True)
class SuggestionStart:
    """What a new suggestion carries.

    Attributes:
        ticket_id: The ticket, locked or just inserted by the caller's transaction.
        intent_override: The intent that staff chose; a retry repeats the failed one's.
        requested_by: The account that asked; absent for `ticket_created`.
    """

    ticket_id: SuggestionTicketId
    trigger: SuggestionTrigger
    intent_override: IntentLabel | None
    requested_by: AccountId | None


@dataclass(frozen=True, slots=True)
class StartedSuggestion:
    """A suggestion inserted by a transaction that has not committed yet.

    Attributes:
        superseded_ids: The suggestions whose pending parts it cancelled.
        cancelled_drafts: The draft parts of those suggestions, which ended `cancelled`.
    """

    suggestion: NewSuggestion
    superseded_ids: tuple[SuggestionId, ...]
    cancelled_drafts: tuple[DraftPartEnd, ...]


@dataclass(frozen=True, slots=True)
class SuggestionStarterPorts:
    """The ports of the starter.

    Attributes:
        ids: Generates suggestion IDs.
        traces: Tells the trace of the request, which the suggestion keeps (LOG-04).
        suggestion_metrics: Where the end of each cancelled draft part is recorded.
        queue: The claim loop of this replica.
        progress: The suggestion progress streams of this replica.
    """

    clock: Clock
    ids: IdGenerator
    traces: TraceContext
    events: EventRecorder
    suggestion_metrics: SuggestionMetrics
    queue: SuggestionQueue
    progress: ProgressNotifier


class SuggestionStarter:
    """Insert a suggestion, supersede the previous one, and announce it after the commit."""

    def __init__(self, ports: SuggestionStarterPorts) -> None:
        self._ports = ports

    async def start(
        self, suggestions: SuggestionStore, tickets: SuggestionTickets, start: SuggestionStart
    ) -> StartedSuggestion:
        """Insert the suggestion in the caller's transaction.

        Returns:
            The suggestion, to announce once the transaction committed.
        """
        now = self._ports.clock.now()
        superseded = await suggestions.cancel_pending_suggestions(start.ticket_id, now)
        suggestion = NewSuggestion(
            suggestion_id=SuggestionId(str(self._ports.ids.generate())),
            ticket_id=start.ticket_id,
            trigger=start.trigger,
            intent_override=start.intent_override,
            requested_by=start.requested_by,
            created_at=now,
            trace_id=self._ports.traces.current_trace_id(),
        )
        await suggestions.insert_suggestion(suggestion)
        await tickets.set_current_suggestion(start.ticket_id, suggestion.suggestion_id)
        return StartedSuggestion(
            suggestion,
            tuple(cancelled.suggestion_id for cancelled in superseded),
            _cancelled_drafts(superseded, now),
        )

    def announce(self, started: StartedSuggestion) -> None:
        """Record the events and metrics of a committed suggestion and wake the loop and streams.

        Args:
            started: The suggestion, committed already.
        """
        suggestion = started.suggestion
        for superseded_id in started.superseded_ids:
            self._ports.events.record(
                EventName.SUGGESTION_SUPERSEDED,
                ticket_id=suggestion.ticket_id,
                suggestion_id=superseded_id,
            )
        for cancelled_draft in started.cancelled_drafts:
            record_draft_part_end(self._ports.suggestion_metrics, cancelled_draft)
        self._ports.events.record(
            EventName.SUGGESTION_REQUESTED,
            ticket_id=suggestion.ticket_id,
            suggestion_id=suggestion.suggestion_id,
            suggestion_trigger=suggestion.trigger.value,
        )
        self._ports.queue.notify_new_suggestion(suggestion.ticket_id, suggestion.suggestion_id)
        self._ports.progress.notify_progress(suggestion.ticket_id)


def _cancelled_drafts(
    superseded: tuple[SupersededSuggestion, ...], cancelled_at: datetime
) -> tuple[DraftPartEnd, ...]:
    # A suggestion has a pending part only while its draft part is pending: every result that
    # ends the draft part ends the analysis part in the same transaction. So the draft part of
    # each superseded suggestion was cancelled.
    return tuple(
        DraftPartEnd(
            trigger=suggestion.trigger,
            status=PartStatus.CANCELLED,
            reason_codes=(),
            created_at=suggestion.created_at,
            ended_at=cancelled_at,
        )
        for suggestion in superseded
    )
