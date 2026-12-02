"""The developer details relay only a stored result of the current contract (CON-21, ESC-05)."""

import json
from pathlib import Path

from app.platform import TraceId
from app.suggestions import SuggestionId, SuggestionTicketId
from app.suggestions.adapters.developer_details_payload import developer_details

EXAMPLES = Path(__file__).parents[4] / "contracts" / "examples"
SUGGESTION = SuggestionId("c187679c-cbc0-4761-85e5-7015f6c3b4a2")
TRACE = TraceId("56cbd34c422ab90bccf63313d41d1102")
TICKET = SuggestionTicketId("TCK-1010")


def _flagged_outcome() -> dict[str, object]:
    example: dict[str, dict[str, object]] = json.loads(
        (EXAMPLES / "createDraft" / "judge-flagged.json").read_text("utf-8")
    )
    return example["value"]


def test_a_part_without_a_result_has_no_details_and_no_defect() -> None:
    details = developer_details(SUGGESTION, TRACE, TICKET, None)

    assert details.evaluation is None
    assert details.pipeline_trace is None
    assert not details.has_defect


def test_a_stored_result_of_the_contract_relays_its_evaluation_and_trace() -> None:
    outcome = _flagged_outcome()

    details = developer_details(SUGGESTION, TRACE, TICKET, outcome)

    assert not details.has_defect
    assert details.evaluation == outcome["evaluation"]
    assert details.pipeline_trace == outcome["pipeline_trace"]


def test_a_stored_result_with_draft_text_in_its_trace_is_a_defect_and_relays_nothing() -> None:
    # A result stored before the contract dropped the text of rejected drafts and `null`.
    old_text = (
        json.dumps(_flagged_outcome())
        .replace('"verdict": "flag"', '"verdict": "FLAG"', 1)
        .replace(
            '"regeneration_count": 0,',
            '"regeneration_count": 0, "reasoning": null, "regeneration_attempts": [{'
            '"attempt_number": 1, "original_draft": "A rejected draft.", '
            '"final_outcome": "FAIL"}],',
            1,
        )
    )
    assert "A rejected draft." in old_text

    details = developer_details(SUGGESTION, TRACE, TICKET, json.loads(old_text))

    assert details.has_defect
    assert details.evaluation is None
    assert details.pipeline_trace is None
