"""The warnings of a suggestion's analysis that staff acknowledge, with the judge's flag."""

from dataclasses import replace

from app.suggestions import (
    AiReasonCode,
    AiWarning,
    Analysis,
    DraftReady,
    NoDraftStatus,
    UnavailablePart,
)
from tests.unit.suggestions.builders import (
    build_analysis,
    build_draft_ready,
    build_no_draft,
    build_suggestion,
)

ANALYSIS_WARNING = AiWarning("w1", AiReasonCode.SOURCE_REVIEW_OVERDUE)
EMBEDDED_FLAG = AiWarning("warning-2", AiReasonCode.JUDGE_FLAGGED)
FLAG_WARNING = AiWarning("judgment-flag", AiReasonCode.JUDGE_FLAGGED)


def _with_warnings(analysis: Analysis, *warnings: AiWarning) -> Analysis:
    return replace(analysis, warnings=warnings)


def _flagged_draft_ready() -> DraftReady:
    # A ready draft whose judge flagged it inside `createDraft`: the flag is a warning of the
    # analysis that the draft response embeds.
    draft = build_draft_ready()
    embedded = _with_warnings(draft.details.analysis, ANALYSIS_WARNING, EMBEDDED_FLAG)
    return replace(draft, details=replace(draft.details, analysis=embedded))


def test_analysis_warnings_add_the_flag_of_a_draft_judged_in_time() -> None:
    suggestion = build_suggestion(
        analysis=_with_warnings(build_analysis(), ANALYSIS_WARNING), draft=_flagged_draft_ready()
    )

    warnings = suggestion.analysis_warnings

    assert warnings == (ANALYSIS_WARNING, FLAG_WARNING)


def test_analysis_warnings_keep_a_flag_that_the_analysis_part_already_holds() -> None:
    draft = _flagged_draft_ready()
    suggestion = build_suggestion(analysis=draft.details.analysis, draft=draft)

    warnings = suggestion.analysis_warnings

    assert warnings == (ANALYSIS_WARNING, EMBEDDED_FLAG)


def test_analysis_warnings_add_nothing_for_a_draft_that_the_judge_did_not_flag() -> None:
    suggestion = build_suggestion(
        analysis=_with_warnings(build_analysis(), ANALYSIS_WARNING),
        draft=build_draft_ready(warning_ids=("draft-w1",)),
    )

    warnings = suggestion.analysis_warnings

    assert warnings == (ANALYSIS_WARNING,)


def test_analysis_warnings_add_nothing_without_a_ready_draft() -> None:
    suggestion = build_suggestion(
        analysis=_with_warnings(build_analysis(), ANALYSIS_WARNING),
        draft=build_no_draft(NoDraftStatus.ABSTAINED),
    )

    warnings = suggestion.analysis_warnings

    assert warnings == (ANALYSIS_WARNING,)


def test_analysis_warnings_are_empty_without_a_ready_analysis() -> None:
    suggestion = build_suggestion(
        analysis=UnavailablePart(AiReasonCode.AI_SERVICE_UNAVAILABLE),
        draft=_flagged_draft_ready(),
    )

    warnings = suggestion.analysis_warnings

    assert warnings == ()
