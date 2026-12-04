"""The developer details of a suggestion, read from its stored draft result (ARCH-15).

The stored result is the `DraftOutcome` that `ai-service` returned. It is validated again with
the generated models in strict mode, so only values of the current contract are relayed
(CON-21). A result that no longer matches, such as one stored before the contract dropped the
text of rejected drafts, gives `has_defect` and nothing else, never a guessed value.

A draft whose judgment was deferred has no evaluation in its result: the evaluation of its
verdict comes later with the judgment (ADR-0043), and is relayed once the judgment is final.
"""

import json

from pydantic import ValidationError

from app.platform import TraceId
from app.suggestions.adapters import generated as contract
from app.suggestions.domain import (
    SuggestionDeveloperDetails,
    SuggestionId,
    SuggestionTicketId,
)


def developer_details(
    suggestion_id: SuggestionId,
    trace_id: TraceId,
    ticket_id: SuggestionTicketId,
    draft_result: object,
    judgment_evaluation: object = None,
) -> SuggestionDeveloperDetails:
    """Return the developer details of a suggestion from the stored result of its draft part.

    Args:
        suggestion_id: The suggestion.
        trace_id: The trace ID of its run.
        ticket_id: Its ticket.
        draft_result: The stored `DraftOutcome`, or None while the part has no result.
        judgment_evaluation: The stored `JudgeEvaluation` of the final deferred judgment of the
            draft, or None without one.

    Returns:
        The details, with `has_defect` when a stored value no longer matches the contract.
    """
    details = SuggestionDeveloperDetails(
        suggestion_id=suggestion_id, trace_id=trace_id, ticket_id=ticket_id, has_defect=False
    )
    if draft_result is None:
        return details
    try:
        outcome = contract.DraftOutcome.model_validate_json(json.dumps(draft_result), strict=True)
        root = outcome.root
        evaluation = root.evaluation
        if not isinstance(evaluation, contract.JudgeEvaluation) and judgment_evaluation is not None:
            evaluation = contract.JudgeEvaluation.model_validate_json(
                json.dumps(judgment_evaluation), strict=True
            )
    except ValidationError:
        return SuggestionDeveloperDetails(
            suggestion_id=suggestion_id, trace_id=trace_id, ticket_id=ticket_id, has_defect=True
        )
    trace = root.pipeline_trace
    return SuggestionDeveloperDetails(
        suggestion_id=suggestion_id,
        trace_id=trace_id,
        ticket_id=ticket_id,
        has_defect=False,
        evaluation=(
            evaluation.model_dump(mode="json")
            if isinstance(evaluation, contract.JudgeEvaluation)
            else None
        ),
        pipeline_trace=(
            trace.model_dump(mode="json") if isinstance(trace, contract.PipelineTrace) else None
        ),
    )
