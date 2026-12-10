"""The ticket workspace and the ticket summaries of the console (backend contract 1.2.0)."""

from dataclasses import dataclass
from datetime import datetime

from app.commerce import AddressedOrder, Order
from app.suggestions import IntentLabel, SentDraftJudgment, Suggestion
from app.tickets.domain.console import ConsoleTicket, TicketAction
from app.tickets.domain.escalations import Escalation
from app.tickets.domain.proposals import ReplyProposal
from app.tickets.domain.replies import SentReply
from app.tickets.domain.reply_requests import StaffReasonCode
from app.tickets.domain.tickets import TicketId, TicketStatus

# The workspace lists at most this many other orders of the customer (`backend` contract
# 1.2.0, `TicketWorkspace.other_orders`, `maxItems`).
OTHER_ORDERS_LIMIT = 20


@dataclass(frozen=True, slots=True, repr=False)
class RestoredSuggestion:
    """A suggestion with the pseudonyms of its AI text restored, for staff only (ADR-0010).

    Attributes:
        suggestion: The suggestion as stored, with placeholders.
        segment_texts: The restored text of each draft segment, in order; empty without a
            ready draft.
        draft_text: The canonical text of the ready draft, built from the restored segments.
        staff_note: The restored staff note, when the draft outcome has one.
        judgment_staff_note: The restored staff note of the deferred judgment of the draft,
            when its verdict has one (ADR-0045).
    """

    suggestion: Suggestion
    segment_texts: tuple[str, ...]
    draft_text: str | None
    staff_note: str | None
    judgment_staff_note: str | None = None


@dataclass(frozen=True, slots=True, repr=False)
class ReplyRecord:
    """A sent reply with the display name of its sender.

    Attributes:
        sent_by_display_name: The name of the account that sent it. Confidential.
        draft_judgment: The deferred judgment of the draft that it sent; absent when it sent
            no draft, or the draft had none (ADR-0045).
    """

    reply: SentReply
    sent_by_display_name: str
    draft_judgment: SentDraftJudgment | None = None


@dataclass(frozen=True, slots=True, repr=False)
class ProposalRecord:
    """A reply proposal with the display name of the staff member who submitted it.

    Attributes:
        proposed_by_display_name: The name of the account that submitted it. Confidential.
        draft_judgment: The deferred judgment of the draft that it is based on; absent when it
            is based on no draft, or the draft had none (ADR-0045).
    """

    proposal: ReplyProposal
    proposed_by_display_name: str
    draft_judgment: SentDraftJudgment | None = None


@dataclass(frozen=True, slots=True, repr=False)
class EscalationRecord:
    """An escalation with the display name of the staff member who escalated.

    Attributes:
        escalated_by_display_name: The name of the account that escalated. Confidential.
    """

    escalation: Escalation
    escalated_by_display_name: str


@dataclass(frozen=True, slots=True, repr=False)
class TicketWorkspace:
    """Everything that staff and managers see of one ticket.

    Attributes:
        customer_display_name: The customer's name. Confidential.
        order: The ticket's order with its address; absent without one.
        other_orders: The customer's other orders, newest first, at most
            `OTHER_ORDERS_LIMIT`. Never sent to ai-service.
        suggestion: The current suggestion, restored; absent in manual mode.
        proposal: The reply proposal, once staff submitted one, also after `closed`.
        escalation: The escalation, once staff escalated, also after `closed`.
        reply: The sent reply, when the ticket is closed.
        allowed_actions: What the caller may do now.
    """

    ticket: ConsoleTicket
    customer_display_name: str
    order: AddressedOrder | None
    other_orders: tuple[Order, ...]
    suggestion: RestoredSuggestion | None
    proposal: ProposalRecord | None
    escalation: EscalationRecord | None
    reply: ReplyRecord | None
    allowed_actions: frozenset[TicketAction]


@dataclass(frozen=True, slots=True, repr=False)
class TicketSummary:
    """One ticket of a console queue.

    Attributes:
        customer_display_name: The customer's name. Confidential.
        suggestion: The current suggestion; absent in manual mode.
    """

    ticket: ConsoleTicket
    customer_display_name: str
    suggestion: Suggestion | None


@dataclass(frozen=True, slots=True, repr=False)
class ConsoleTicketFilter:
    """What narrows a console queue (inbox search and filters design).

    Several conditions combine with AND; the values of one condition with OR. A filter never
    widens what a role may list.

    Attributes:
        search: Text that the ticket ID or the order ID equals, or that the customer's name
            contains, ignoring case and accents. Confidential: never in a cursor or a log.
        intents: The current intents to keep; empty means every intent.
        escalation_reasons: The staff reason codes of the escalation to keep; empty means no
            condition on the escalation.
    """

    search: str | None = None
    intents: frozenset[IntentLabel] = frozenset()
    escalation_reasons: frozenset[StaffReasonCode] = frozenset()


@dataclass(frozen=True, slots=True)
class ConsoleTicketPosition:
    """The place of a ticket in the order of its queue, from Internal values only.

    Attributes:
        status: The queue; a cursor of one queue is refused by another.
        moment: `created_at`, or `closed_at` in the `closed` queue.
    """

    status: TicketStatus
    moment: datetime
    ticket_id: TicketId


@dataclass(frozen=True, slots=True, repr=False)
class TicketSummaryPage:
    """One page of a console queue.

    Attributes:
        next_position: The last ticket of the page when more follow.
    """

    items: tuple[TicketSummary, ...]
    next_position: ConsoleTicketPosition | None
