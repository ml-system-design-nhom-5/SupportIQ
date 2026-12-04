"""The rules of a deferred judgment (ADR-0045): its warning, its status, and its marks."""

from datetime import timedelta

import pytest

from app.suggestions import (
    AiReasonCode,
    DraftJudgment,
    JudgmentStatus,
    describe_sent_judgment,
)
from tests.unit.platform.fakes import FAKE_CLOCK_START

CREATED = FAKE_CLOCK_START
MARKED = CREATED + timedelta(seconds=5)
VERDICT = CREATED + timedelta(seconds=20)


def _judgment(
    status: JudgmentStatus,
    *,
    marked: bool = False,
    is_final: bool = True,
) -> DraftJudgment:
    return DraftJudgment(
        status=status,
        staff_note=None,
        created_at=CREATED,
        completed_at=VERDICT if is_final else None,
        sent_before_verdict_at=MARKED if marked else None,
    )


@pytest.mark.parametrize(
    ("status", "warning_id", "reason_code"),
    [
        (JudgmentStatus.PENDING, "judgment-pending", AiReasonCode.JUDGE_PENDING),
        (JudgmentStatus.FLAG, "judgment-flag", AiReasonCode.JUDGE_FLAGGED),
        (JudgmentStatus.FAIL, "judgment-fail", AiReasonCode.JUDGE_REJECTED),
        (
            JudgmentStatus.INSUFFICIENT,
            "judgment-insufficient",
            AiReasonCode.MISSING_INFORMATION,
        ),
        (JudgmentStatus.UNAVAILABLE, "judgment-unavailable", AiReasonCode.JUDGE_UNAVAILABLE),
        (JudgmentStatus.CANCELLED, "judgment-unavailable", AiReasonCode.JUDGE_UNAVAILABLE),
    ],
)
def test_each_status_but_pass_has_a_warning_of_its_own(
    status: JudgmentStatus, warning_id: str, reason_code: AiReasonCode
) -> None:
    warning = _judgment(status, is_final=status is not JudgmentStatus.PENDING).warning

    assert warning is not None
    assert (warning.warning_id, warning.reason_code) == (warning_id, reason_code)


def test_a_passed_judgment_has_no_warning() -> None:
    assert _judgment(JudgmentStatus.PASS).warning is None


def test_a_cancelled_judgment_reads_as_unavailable() -> None:
    assert _judgment(JudgmentStatus.CANCELLED).shown_status is JudgmentStatus.UNAVAILABLE


def test_only_a_pending_judgment_without_a_mark_gets_one() -> None:
    pending = _judgment(JudgmentStatus.PENDING, is_final=False)

    marked = pending.mark_sent_before_verdict(MARKED)

    assert marked.sent_before_verdict_at == MARKED
    assert marked.mark_sent_before_verdict(VERDICT).sent_before_verdict_at == MARKED
    assert (
        _judgment(JudgmentStatus.FAIL).mark_sent_before_verdict(MARKED).sent_before_verdict_at
        is None
    )


def test_a_reply_sent_before_a_fail_verdict_needs_review() -> None:
    described = describe_sent_judgment(_judgment(JudgmentStatus.FAIL, marked=True), MARKED)

    assert described.is_sent_before_verdict
    assert described.is_review_needed


def test_a_reply_sent_before_a_pass_verdict_needs_no_review() -> None:
    described = describe_sent_judgment(_judgment(JudgmentStatus.PASS, marked=True), MARKED)

    assert described.is_sent_before_verdict
    assert not described.is_review_needed


def test_a_reply_sent_after_the_verdict_was_not_sent_before_it() -> None:
    # A proposal before the verdict marked the judgment; the manager sent it after the verdict.
    described = describe_sent_judgment(
        _judgment(JudgmentStatus.FAIL, marked=True), VERDICT + timedelta(seconds=1)
    )

    assert not described.is_sent_before_verdict
    assert not described.is_review_needed


def test_a_reply_sent_while_the_judgment_is_still_pending_needs_no_review_yet() -> None:
    described = describe_sent_judgment(
        _judgment(JudgmentStatus.PENDING, marked=True, is_final=False), MARKED
    )

    assert described.is_sent_before_verdict
    assert not described.is_review_needed
