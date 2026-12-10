"""The stores and ports of the console use cases, and the reads that several of them share."""

from dataclasses import dataclass

from app.accounts import Authorizer, StaffDirectory
from app.audit import AuditLog
from app.commerce import CustomerRecords
from app.idempotency import IdempotencyGuard, IdempotencyStore
from app.platform import (
    AiServiceMetrics,
    Clock,
    EventRecorder,
    IdGenerator,
    StaffMetrics,
    StepTracer,
    TraceContext,
)
from app.pseudonymization import MapTicketId
from app.suggestions import (
    AiService,
    DraftReady,
    PseudonymRestorer,
    Suggestion,
    SuggestionStarter,
    SuggestionStore,
    SuggestionTickets,
)
from app.tickets.domain import (
    ConsoleTicket,
    ConsoleTicketStore,
    EscalationStore,
    HandlingMode,
    ReplyProposalStore,
    ReplyStore,
    RestoredSuggestion,
    TicketStateStore,
    build_draft_text,
)


@dataclass(frozen=True, slots=True)
class ConsoleStores:
    """The stores of the console use cases, all in one transaction.

    Attributes:
        ticket_states: The state of a locked ticket: its handling clock, queue, and closing.
        links: The ticket rows that suggestions reads and links.
        records: The customers' commerce records, read-only.
        staff: The display names of staff and managers.
        restorer: Restores pseudonyms in AI text, in this transaction.
    """

    tickets: ConsoleTicketStore
    ticket_states: TicketStateStore
    replies: ReplyStore
    proposals: ReplyProposalStore
    escalations: EscalationStore
    suggestions: SuggestionStore
    links: SuggestionTickets
    records: CustomerRecords
    staff: StaffDirectory
    restorer: PseudonymRestorer
    idempotency: IdempotencyStore
    audit: AuditLog


@dataclass(frozen=True, slots=True)
class ConsolePorts:
    """The ports of the console use cases besides their stores.

    Attributes:
        ids: Generates the IDs of new records.
        staff_metrics: Where committed decisions and replies are recorded.
        ai_service_metrics: Where a failed call to ai-service is counted.
        ai_service: The client of ai-service, for the KB version of a first view.
    """

    authorizer: Authorizer
    guard: IdempotencyGuard
    clock: Clock
    ids: IdGenerator
    traces: TraceContext
    events: EventRecorder
    staff_metrics: StaffMetrics
    ai_service_metrics: AiServiceMetrics
    steps: StepTracer
    starter: SuggestionStarter
    ai_service: AiService


async def load_current_suggestion(
    suggestions: SuggestionStore, ticket: ConsoleTicket
) -> Suggestion | None:
    """Load the current suggestion of a ticket in assisted mode.

    Returns:
        The suggestion, or None in manual mode or before the first one.
    """
    if ticket.handling_mode is HandlingMode.MANUAL or ticket.current_suggestion_id is None:
        return None
    return await suggestions.load_suggestion(ticket.current_suggestion_id)


async def restore_suggestion(
    restorer: PseudonymRestorer, suggestion: Suggestion
) -> RestoredSuggestion:
    """Restore the pseudonyms of a suggestion's draft and its two staff notes (ADR-0010).

    Args:
        restorer: Restores pseudonyms in the caller's transaction.
        suggestion: The suggestion as stored.

    Returns:
        The suggestion with its restored texts and the canonical draft text.
    """
    draft = suggestion.ready_draft
    segments = () if draft is None else draft.draft.segments
    note = suggestion.staff_note
    judgment_note = None if suggestion.judgment is None else suggestion.judgment.staff_note
    notes = tuple(text for text in (note, judgment_note) if text is not None)
    restored = await restorer.restore(
        MapTicketId(suggestion.ticket_id), (*(segment.text for segment in segments), *notes)
    )
    segment_texts = restored[: len(segments)]
    restored_notes = iter(restored[len(segments) :])
    return RestoredSuggestion(
        suggestion=suggestion,
        segment_texts=segment_texts,
        draft_text=_draft_text(draft, segment_texts),
        staff_note=None if note is None else next(restored_notes),
        judgment_staff_note=None if judgment_note is None else next(restored_notes),
    )


def _draft_text(draft: DraftReady | None, segment_texts: tuple[str, ...]) -> str | None:
    if draft is None:
        return None
    return build_draft_text(
        tuple(
            (segment.paragraph_index, text)
            for segment, text in zip(draft.draft.segments, segment_texts, strict=True)
        )
    )
