"""The body of `getSuggestionDeveloperDetails` follows the contract (CON-08, CON-21)."""

import json
from pathlib import Path

from app.platform import TraceId
from app.suggestions import (
    JsonObject,
    SuggestionDeveloperDetails,
    SuggestionId,
    SuggestionTicketId,
)
from app.tickets.api.developer_details_views import developer_details_body

EXAMPLES = Path(__file__).parents[4] / "contracts" / "examples" / "getSuggestionDeveloperDetails"


def _example(name: str) -> dict[str, object]:
    example: dict[str, dict[str, object]] = json.loads(
        (EXAMPLES / f"{name}.json").read_text("utf-8")
    )
    return example["value"]


def test_details_without_a_trace_leave_both_fields_out_and_never_send_null() -> None:
    details = SuggestionDeveloperDetails(
        suggestion_id=SuggestionId("c187679c-cbc0-4761-85e5-7015f6c3b4a2"),
        trace_id=TraceId("56cbd34c422ab90bccf63313d41d1102"),
        ticket_id=SuggestionTicketId("TCK-1010"),
        has_defect=False,
    )

    assert developer_details_body(details) == _example("ready")


def test_details_of_a_regeneration_send_the_example_of_the_contract_unchanged() -> None:
    text = (EXAMPLES / "regenerated.json").read_text("utf-8")
    evaluation: JsonObject = json.loads(text)["value"]["evaluation"]
    trace: JsonObject = json.loads(text)["value"]["pipeline_trace"]
    details = SuggestionDeveloperDetails(
        suggestion_id=SuggestionId("c187679c-cbc0-4761-85e5-7015f6c3b4a2"),
        trace_id=TraceId("56cbd34c422ab90bccf63313d41d1102"),
        ticket_id=SuggestionTicketId("TCK-1010"),
        has_defect=False,
        evaluation=evaluation,
        pipeline_trace=trace,
    )

    body = developer_details_body(details)

    assert body == _example("regenerated")
    assert 'original_draft"' not in json.dumps(body)
