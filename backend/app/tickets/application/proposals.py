"""Submit a reply proposal for a manager to send (`createReplyProposal`, FR-06).

Staff propose the reply of a ticket that requires authority, or of any other `open` ticket
that they want a manager to review. The proposal moves the ticket to `awaiting_approval` and
never reaches the customer: only `sendReply` writes a reply (FR-04). The proposal, the
ticket's new state, the audit entry, and the idempotency record commit together.
"""

from collections.abc import Callable

from app.accounts import Principal, SupportPrincipal
from app.audit import AuditEventType
from app.idempotency import (
    IdempotencyKey,
    IdempotentRequest,
    RepeatedRequest,
    RequesterId,
    StoredResponse,
    build_idempotent_request,
)
from app.platform import EventName, OperationId, TransactionRunner
from app.suggestions import Suggestion
from app.tickets.application.canonical_requests import to_canonical_reply
from app.tickets.application.console_actions import (
    ActionContext,
    begin_action,
    build_audit_entry,
    load_display_name,
)
from app.tickets.application.console_ports import (
    ConsolePorts,
    ConsoleStores,
    load_current_suggestion,
)
from app.tickets.application.draft_judgments import mark_sent_before_verdict
from app.tickets.domain import (
    ConsoleTicket,
    ProposalId,
    ProposalRecord,
    ProposalRequest,
    ReplyProposal,
    TicketId,
    TicketNotFoundError,
    TicketStatus,
    check_proposal_allowed,
    check_suggestion_is_current,
    describe_proposal_judgment,
    validate_reply_body,
)


class CreateReplyProposal:
    """Store a reply that staff prepared for a manager to send (`createReplyProposal`)."""

    def __init__(
        self,
        transactions: TransactionRunner[ConsoleStores],
        ports: ConsolePorts,
        render_response: Callable[[ProposalRecord], StoredResponse],
    ) -> None:
        """Keep the dependencies.

        Args:
            transactions: Opens the transaction of the proposal.
            ports: The ports.
            render_response: Writes the `201` response, the one that every repeat of the
                request returns. The interface layer provides it.
        """
        self._transactions = transactions
        self._ports = ports
        self._render_response = render_response

    def authorize(self, principal: Principal) -> SupportPrincipal:
        """Allow only staff, before the request is parsed; a manager sends replies instead.

        Returns:
            The caller as a staff member.

        Raises:
            ForbiddenRoleError: The caller is a customer, an admin, or a manager.
        """
        return self._ports.authorizer.require_staff(principal, OperationId.CREATE_REPLY_PROPOSAL)

    async def execute(
        self,
        support: SupportPrincipal,
        ticket_id: TicketId,
        proposal: ProposalRequest,
        key: IdempotencyKey,
    ) -> StoredResponse:
        """Store the proposal, or return the response of the first request with this key.

        Args:
            support: The caller, from `authorize`.
            ticket_id: The ticket.
            proposal: The body of the request, parsed.
            key: The `Idempotency-Key`.

        Returns:
            The `201` response with the proposal.

        Raises:
            TicketNotFoundError: The ticket is unknown.
            IdempotencyKeyReusedError: The key was used with a different request.
            InvalidTicketStateError: The ticket is not `open`.
            SuggestionPendingError: A part of the current suggestion is pending.
            SuggestionSupersededError: The body names another suggestion.
            InvalidRequestError: A body rule of the basis is broken (422).
            DatabaseUnavailableError: The database is not available or a timeout fired.
        """
        request = _build_request(support, ticket_id, proposal, key)
        self._ports.steps.record_ticket(ticket_id)
        async with self._transactions.begin() as transaction:
            stores = transaction.stores
            ticket = await stores.tickets.lock_console_ticket(ticket_id)
            if ticket is None:
                raise TicketNotFoundError
            claim = await self._ports.guard.claim(stores.idempotency, request)
            if isinstance(claim, RepeatedRequest):
                return claim.response
            suggestion = await _check_proposal(stores, ticket, proposal)
            action = begin_action(self._ports, ticket, support)
            response = self._render_response(
                await self._submit(stores, action, proposal, suggestion)
            )
            await stores.idempotency.save_response(request, response)
            await transaction.commit()
        self._ports.events.record(EventName.REPLY_PROPOSAL_SUBMITTED, ticket_id=ticket_id)
        return response

    async def _submit(
        self,
        stores: ConsoleStores,
        action: ActionContext,
        request: ProposalRequest,
        suggestion: Suggestion | None,
    ) -> ProposalRecord:
        proposal = ReplyProposal(
            proposal_id=ProposalId(self._ports.ids.generate()),
            ticket_id=action.ticket_id,
            request=request,
            proposed_by=action.actor,
            created_at=action.acted_at,
        )
        await stores.proposals.insert_proposal(proposal)
        await stores.ticket_states.move_to_manager_queue(
            action.ticket_id, TicketStatus.AWAITING_APPROVAL
        )
        await stores.audit.append(
            build_audit_entry(
                self._ports,
                action,
                AuditEventType.REPLY_PROPOSAL_SUBMITTED,
                {"proposal_id": str(proposal.proposal_id), "basis": request.basis.value},
            )
        )
        # A proposal of the draft before its verdict is recorded as such (ADR-0045).
        suggestion = await mark_sent_before_verdict(stores, suggestion, request, action.acted_at)
        return ProposalRecord(
            proposal,
            await load_display_name(stores, action.actor),
            describe_proposal_judgment(proposal, suggestion),
        )


def _build_request(
    support: SupportPrincipal, ticket_id: TicketId, proposal: ProposalRequest, key: IdempotencyKey
) -> IdempotentRequest:
    return build_idempotent_request(
        RequesterId(support.account_id),
        OperationId.CREATE_REPLY_PROPOSAL,
        key,
        to_canonical_reply(ticket_id, proposal),
    )


async def _check_proposal(
    stores: ConsoleStores, ticket: ConsoleTicket, proposal: ProposalRequest
) -> Suggestion | None:
    # Steps 4 to 8 of the check order, after the lock and the idempotency claim.
    suggestion = await load_current_suggestion(stores.suggestions, ticket)
    check_proposal_allowed(ticket, suggestion)
    check_suggestion_is_current(ticket, proposal.suggestion_id)
    validate_reply_body(ticket, suggestion, proposal)
    return suggestion
