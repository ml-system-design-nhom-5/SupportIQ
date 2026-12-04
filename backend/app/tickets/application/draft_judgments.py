"""The deferred judgment of the draft of a reply or a proposal (ADR-0043, statement 4).

A reply or a proposal that sends the draft while its judgment is pending marks the judgment in
its own transaction, so a later verdict other than `pass` shows that it needs review. The views
of replies and proposals read the judgment of the suggestion that they name.
"""

from collections.abc import Mapping
from dataclasses import replace
from datetime import datetime

from app.suggestions import Suggestion, SuggestionId
from app.tickets.application.console_ports import ConsoleStores
from app.tickets.domain import ReplyProposal, ResolvedReply, SentReply, is_based_on_draft


async def mark_sent_before_verdict(
    stores: ConsoleStores,
    suggestion: Suggestion | None,
    reply: ResolvedReply,
    stored_at: datetime,
) -> Suggestion | None:
    """Mark the pending judgment of the draft that a reply or a proposal sends.

    Args:
        stores: The stores of the caller's transaction.
        suggestion: The ticket's current suggestion, as the checks read it.
        reply: The body of the request, with the proposal that it sends resolved.
        stored_at: When the reply is sent or the proposal submitted.

    Returns:
        The suggestion as the mark leaves it, for the response of the request.
    """
    judgment = None if suggestion is None else suggestion.judgment
    if suggestion is None or judgment is None or not judgment.is_pending:
        return suggestion
    if not is_based_on_draft(reply):
        return suggestion
    await stores.suggestions.mark_sent_before_verdict(suggestion.suggestion_id, stored_at)
    return replace(suggestion, judgment=judgment.mark_sent_before_verdict(stored_at))


async def load_named_suggestions(
    stores: ConsoleStores,
    current: Suggestion | None,
    proposal: ReplyProposal | None,
    reply: SentReply | None,
) -> Mapping[SuggestionId, Suggestion]:
    """Load the suggestions that a ticket's proposal and reply name, for their judgments.

    They name the ticket's current suggestion when they send its draft, so the current one is
    reused; any other is read.

    Args:
        stores: The stores of the caller's transaction.
        current: The ticket's current suggestion, when it has one.
        proposal: The ticket's proposal, when it has one.
        reply: The ticket's reply, when it has one.

    Returns:
        Each named suggestion by its ID.
    """
    named = {
        suggestion_id
        for suggestion_id in (
            None if proposal is None else proposal.request.suggestion_id,
            None if reply is None else reply.suggestion_id,
        )
        if suggestion_id is not None
    }
    if current is not None and named <= {current.suggestion_id}:
        return {current.suggestion_id: current} if named else {}
    return await stores.suggestions.load_suggestions(frozenset(named))
