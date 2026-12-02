"""Map the developer details of a suggestion to the contract (`SuggestionDeveloperDetails`).

The trace and the evaluation were validated against the `ai-service` contract when they were
read; they are validated here again against the `backend` contract, which shares their
schemas, so a response never holds a field outside it (CON-21). Optional values stay absent,
never `null` (CON-08).
"""

from uuid import UUID

from pydantic import MISSING

from app.generated import JudgeEvaluation, PipelineTrace
from app.generated import SuggestionDeveloperDetails as ContractDeveloperDetails
from app.suggestions import SuggestionDeveloperDetails


def developer_details_body(details: SuggestionDeveloperDetails) -> dict[str, object]:
    """Return the JSON body of `getSuggestionDeveloperDetails`.

    Args:
        details: The developer details.

    Returns:
        The body, as JSON values.
    """
    body = ContractDeveloperDetails(
        suggestion_id=UUID(details.suggestion_id),
        trace_id=str(details.trace_id),
        ticket_id=str(details.ticket_id),
        has_defect=details.has_defect,
        evaluation=(
            MISSING
            if details.evaluation is None
            else JudgeEvaluation.model_validate(details.evaluation)
        ),
        pipeline_trace=(
            MISSING
            if details.pipeline_trace is None
            else PipelineTrace.model_validate(details.pipeline_trace)
        ),
    )
    return body.model_dump(mode="json")
