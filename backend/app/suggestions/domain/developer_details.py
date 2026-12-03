"""The developer details of one suggestion: its pipeline trace and judge evaluation (UI-35).

`backend` relays both as `ai-service` returned them, after it validated them against the
contract, so they hold no field outside it (CON-21). They never hold the text of a draft: a
rejected draft is never shown (ESC-05). A stored result that no longer matches the contract,
such as one written before the contract dropped draft text, is reported as a defect and never
relayed.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from app.platform import TraceId
from app.suggestions.domain.suggestions import SuggestionId, SuggestionTicketId

# A JSON value that the contract validated, relayed without a change.
type JsonValue = str | int | float | bool | Sequence[JsonValue] | Mapping[str, JsonValue] | None
type JsonObject = Mapping[str, JsonValue]


@dataclass(frozen=True, slots=True)
class SuggestionDeveloperDetails:
    """The developer details of one suggestion.

    Attributes:
        suggestion_id: The suggestion.
        trace_id: The W3C trace ID of its run.
        ticket_id: Its ticket.
        has_defect: Whether the stored draft result no longer matches the contract.
        evaluation: The `JudgeEvaluation`, or None when the judge did not run or failed.
        pipeline_trace: The `PipelineTrace`, or None when the draft part has no result yet.
    """

    suggestion_id: SuggestionId
    trace_id: TraceId
    ticket_id: SuggestionTicketId
    has_defect: bool
    evaluation: JsonObject | None = None
    pipeline_trace: JsonObject | None = None
