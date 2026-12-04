"""The developer details relay only a stored result of the current contract (CON-21, ESC-05).

A draft whose judgment was deferred relays the evaluation of its final judgment (ADR-0045).
"""

import json
from pathlib import Path

from app.platform import TraceId
from app.suggestions import SuggestionId, SuggestionTicketId
from app.suggestions.adapters.developer_details_payload import developer_details

EXAMPLES = Path(__file__).parents[4] / "contracts" / "examples"
SUGGESTION = SuggestionId("c187679c-cbc0-4761-85e5-7015f6c3b4a2")
TRACE = TraceId("56cbd34c422ab90bccf63313d41d1102")
TICKET = SuggestionTicketId("TCK-1010")


def _example(operation: str, name: str) -> dict[str, object]:
    example: dict[str, dict[str, object]] = json.loads(
        (EXAMPLES / operation / f"{name}.json").read_text("utf-8")
    )
    return example["value"]


def _flagged_outcome() -> dict[str, object]:
    return _example("createDraft", "judge-flagged")


def _deferred_outcome() -> dict[str, object]:
    return _example("createDraft", "judgment-pending")


def _judgment_evaluation() -> object:
    return _example("createDraftJudgment", "pass")["evaluation"]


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


def test_a_deferred_draft_relays_the_evaluation_of_its_final_judgment() -> None:
    outcome = _deferred_outcome()
    assert "evaluation" not in outcome

    details = developer_details(SUGGESTION, TRACE, TICKET, outcome, _judgment_evaluation())

    assert not details.has_defect
    assert details.evaluation == _judgment_evaluation()
    assert details.pipeline_trace == outcome.get("pipeline_trace")


def test_a_deferred_draft_without_a_final_judgment_has_no_evaluation() -> None:
    details = developer_details(SUGGESTION, TRACE, TICKET, _deferred_outcome(), None)

    assert not details.has_defect
    assert details.evaluation is None


def test_the_evaluation_of_the_draft_result_wins_over_a_judgment() -> None:
    outcome = _flagged_outcome()

    details = developer_details(SUGGESTION, TRACE, TICKET, outcome, _judgment_evaluation())

    assert details.evaluation == outcome["evaluation"]


def test_a_judgment_evaluation_outside_the_contract_is_a_defect_and_relays_nothing() -> None:
    evaluation = {"verdict": "a_verdict_of_a_later_version"}

    details = developer_details(SUGGESTION, TRACE, TICKET, _deferred_outcome(), evaluation)

    assert details.has_defect
    assert details.evaluation is None
    assert details.pipeline_trace is None
