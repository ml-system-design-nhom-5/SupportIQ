"""Replies, the body rules of their bases, and the canonical text of a draft (contracts v1 design).

A reply body and a staff note are Confidential, so the classes that hold them have no
generated `repr` (LOG-29).
"""

from dataclasses import dataclass
from datetime import datetime
from typing import NewType, Self, assert_never
from uuid import UUID

from app.accounts import AccountId
from app.platform import InvalidRequestError
from app.pseudonymization import contains_placeholder
from app.suggestions import (
    Analysis,
    SentDraftJudgment,
    Suggestion,
    SuggestionId,
    describe_sent_judgment,
    get_part_status,
)
from app.tickets.domain.console import ConsoleTicket
from app.tickets.domain.proposals import ReplyProposal, ResolvedReply, SentProposal
from app.tickets.domain.reply_requests import (
    AiDraftReply,
    NoAiDraftReply,
    ProposalId,
    ProposalReply,
    RejectedAiDraftReply,
    ReplyBasis,
    StaffReasonCode,
)
from app.tickets.domain.tickets import TicketId, TicketStatus

ReplyId = NewType("ReplyId", UUID)

_PARAGRAPH_SEPARATOR = "\n\n"
_SEGMENT_SEPARATOR = " "
_NO_DRAFT_STATUS = "absent"


@dataclass(frozen=True, slots=True, repr=False)
class SentReply:
    """A reply as stored and as the console shows it.

    Attributes:
        body: The text that the customer reads.
        suggestion_id: The suggestion it names, when it names one.
        proposal_id: The proposal it comes from, when it comes from one.
        note: The note, when there is one.
        sent_at: When it was sent.
    """

    reply_id: ReplyId
    ticket_id: TicketId
    basis: ReplyBasis
    body: str
    suggestion_id: SuggestionId | None
    proposal_id: ProposalId | None
    acknowledged_warning_ids: tuple[str, ...]
    staff_reason_codes: tuple[StaffReasonCode, ...]
    note: str | None
    sent_by: AccountId
    sent_at: datetime


class ReplyBasisInvalidError(InvalidRequestError):
    """The basis of a reply is not valid for the ticket: its draft or its proposal (422).

    Each named constructor builds one fixed detail from statuses only (PY-23, ERR-02).
    """

    @classmethod
    def for_current_draft(cls, basis: ReplyBasis, suggestion: Suggestion | None) -> Self:
        """Build the error of a basis that the ticket's state or its current draft refuses.

        Args:
            basis: The basis of the body.
            suggestion: The ticket's current suggestion, when it has one.

        Returns:
            The error, whose detail names the basis and the status of the current draft.
        """
        draft_status = _draft_status_name(suggestion)
        return cls(
            f"The basis {basis.value} is not valid while the current draft is {draft_status}."
        )

    @classmethod
    def for_other_proposal(cls) -> Self:
        """Build the error of a `reply_proposal` body that names no proposal of the ticket.

        Returns:
            The error of contract `InvalidReply`: "`reply_proposal` with another proposal".
        """
        return cls(
            f"The basis {ReplyBasis.REPLY_PROPOSAL.value} is not valid with a proposal_id that"
            " is not the proposal of the ticket."
        )


class WarningsNotAcknowledgedError(InvalidRequestError):
    """A reply based on a draft does not acknowledge every warning of its suggestion (422).

    The warning of the deferred judgment of the draft is one of them (ADR-0045).
    """

    def __init__(self) -> None:
        super().__init__(
            "Every warning of the suggestion must be acknowledged in acknowledged_warning_ids."
        )


class NoteRequiredError(InvalidRequestError):
    """`staff_reason_codes` contains `other` and the note is absent (422)."""

    def __init__(self) -> None:
        super().__init__("A note is required when staff_reason_codes contains other.")


class PlaceholderInBodyError(InvalidRequestError):
    """A reply or proposal body contains a placeholder, which never reaches a customer (422)."""

    def __init__(self) -> None:
        """Build the error with its fixed detail (SEC-38)."""
        super().__init__(
            "The body contains a placeholder. Replace it with the text that the customer should"
            " read."
        )


def parse_sent_proposal(reply: ProposalReply, proposal: ReplyProposal | None) -> SentProposal:
    """Turn a manager's reply on a proposal into the ticket's proposal and the body it sends.

    This is the first rule of the basis `reply_proposal`, in step 8 of the check order.

    Args:
        reply: The body of the request.
        proposal: The proposal of the ticket, or None when it has none.

    Returns:
        The proposal with the body that the manager sends.

    Raises:
        ReplyBasisInvalidError: The body names another proposal, or the ticket has none.
    """
    # The ID of the body is an opaque string, so it is compared and never parsed (CON-15).
    if proposal is None or str(proposal.proposal_id) != reply.proposal_id:
        raise ReplyBasisInvalidError.for_other_proposal()
    return SentProposal(proposal, reply.body)


def validate_reply_body(
    ticket: ConsoleTicket, suggestion: Suggestion | None, reply: ResolvedReply
) -> None:
    """Run step 8 of the check order: the body rules of the basis.

    The rules run in the order of the design: the basis, the warnings, the note, and the
    placeholder. A reply proposal follows the same rules as the reply that it stands for.

    Args:
        ticket: The ticket.
        suggestion: Its current suggestion, when it has one.
        reply: The body of the request, with the proposal that it sends resolved.

    Raises:
        ReplyBasisInvalidError: The basis is not valid for the ticket or its draft.
        WarningsNotAcknowledgedError: A warning of the draft is not acknowledged.
        NoteRequiredError: `other` without a note.
        PlaceholderInBodyError: The body contains a placeholder (SEC-38).
    """
    _validate_basis(ticket, suggestion, reply)
    match reply:
        case AiDraftReply():
            if reply.acknowledged_warning_ids != _warning_ids(suggestion):
                raise WarningsNotAcknowledgedError
            validate_staff_note(reply.staff_reason_codes, reply.note)
        case RejectedAiDraftReply():
            validate_staff_note(reply.staff_reason_codes, reply.note)
        case NoAiDraftReply() | SentProposal():
            pass
        case _:
            assert_never(reply)
    if contains_placeholder(reply.body):
        raise PlaceholderInBodyError


def validate_staff_note(staff_reason_codes: tuple[StaffReasonCode, ...], note: str | None) -> None:
    """Check that staff wrote a note when a reason code is `other` (ADR-0006).

    Args:
        staff_reason_codes: The staff reason codes of the body.
        note: The staff note, when there is one.

    Raises:
        NoteRequiredError: `other` without a note.
    """
    if StaffReasonCode.OTHER in staff_reason_codes and note is None:
        raise NoteRequiredError


def build_draft_text(segments: tuple[tuple[int, str], ...]) -> str:
    """Join draft segments into the canonical plain-text body (contracts v1 design).

    Segments of one paragraph are joined by one space, and paragraphs by one blank line.

    Args:
        segments: The paragraph index and the restored text of each segment, in order.
    """
    paragraphs: list[list[str]] = []
    last_index: int | None = None
    for paragraph_index, text in segments:
        if paragraph_index != last_index:
            paragraphs.append([])
            last_index = paragraph_index
        paragraphs[-1].append(text)
    return _PARAGRAPH_SEPARATOR.join(_SEGMENT_SEPARATOR.join(parts) for parts in paragraphs)


def _validate_basis(
    ticket: ConsoleTicket, suggestion: Suggestion | None, reply: ResolvedReply
) -> None:
    has_ready_draft = suggestion is not None and suggestion.ready_draft is not None
    is_awaiting_approval = ticket.status is TicketStatus.AWAITING_APPROVAL
    match reply:
        case AiDraftReply() | RejectedAiDraftReply():
            is_valid = has_ready_draft and not is_awaiting_approval
        case NoAiDraftReply():
            is_valid = not has_ready_draft and not is_awaiting_approval
        case SentProposal():
            is_valid = is_awaiting_approval
        case _:
            assert_never(reply)
    if not is_valid:
        raise ReplyBasisInvalidError.for_current_draft(reply.basis, suggestion)


def is_based_on_draft(reply: ResolvedReply) -> bool:
    """Tell whether a reply or a proposal sends the text of the AI draft (ADR-0045).

    A reply on the draft, and a manager's send of a proposal on the draft, are; a reply that
    rejects the draft or has none is not.

    Args:
        reply: The body of the request, with the proposal that it sends resolved.
    """
    match reply:
        case SentProposal():
            return reply.proposal.request.basis is ReplyBasis.AI_DRAFT
        case AiDraftReply() | RejectedAiDraftReply() | NoAiDraftReply():
            return reply.basis is ReplyBasis.AI_DRAFT
        case _:
            assert_never(reply)


def describe_reply_judgment(
    reply: SentReply, proposal: ReplyProposal | None, suggestion: Suggestion | None
) -> SentDraftJudgment | None:
    """Describe the deferred judgment of the draft that a reply sent.

    Args:
        reply: The reply.
        proposal: The proposal that it sent, when its basis is `reply_proposal`.
        suggestion: The suggestion that it names, when it names one.

    Returns:
        The judgment, or None when the reply does not send the draft, or the draft had no
        deferred judgment.
    """
    is_on_draft = reply.basis is ReplyBasis.AI_DRAFT or (
        reply.basis is ReplyBasis.REPLY_PROPOSAL
        and proposal is not None
        and proposal.request.basis is ReplyBasis.AI_DRAFT
    )
    return _sent_judgment(is_on_draft, reply.suggestion_id, reply.sent_at, suggestion)


def describe_proposal_judgment(
    proposal: ReplyProposal, suggestion: Suggestion | None
) -> SentDraftJudgment | None:
    """Describe the deferred judgment of the draft that a proposal is based on.

    Args:
        proposal: The proposal.
        suggestion: The suggestion that it names, when it names one.

    Returns:
        The judgment, or None when the proposal is not based on the draft, or the draft had
        no deferred judgment.
    """
    request = proposal.request
    return _sent_judgment(
        request.basis is ReplyBasis.AI_DRAFT,
        request.suggestion_id,
        proposal.created_at,
        suggestion,
    )


def _sent_judgment(
    is_on_draft: bool,
    suggestion_id: SuggestionId | None,
    stored_at: datetime,
    suggestion: Suggestion | None,
) -> SentDraftJudgment | None:
    if not is_on_draft or suggestion is None or suggestion.suggestion_id != suggestion_id:
        return None
    if suggestion.judgment is None:
        return None
    return describe_sent_judgment(suggestion.judgment, stored_at)


def _warning_ids(suggestion: Suggestion | None) -> frozenset[str]:
    # The warnings that the workspace shows: those of the analysis part, from the analysis
    # call or, when that call failed, from the draft response, and the warning of the deferred
    # judgment of the draft (ADR-0045). Two calls may name their warnings differently, so the
    # analysis inside the draft response never decides.
    if suggestion is None:
        return frozenset()
    warning_ids: set[str] = set()
    if isinstance(suggestion.analysis, Analysis):
        warning_ids.update(warning.warning_id for warning in suggestion.analysis.warnings)
    judgment_warning = None if suggestion.judgment is None else suggestion.judgment.warning
    if judgment_warning is not None:
        warning_ids.add(judgment_warning.warning_id)
    return frozenset(warning_ids)


def _draft_status_name(suggestion: Suggestion | None) -> str:
    if suggestion is None:
        return _NO_DRAFT_STATUS
    return get_part_status(suggestion.draft).value
