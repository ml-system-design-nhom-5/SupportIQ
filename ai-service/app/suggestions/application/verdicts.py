"""The records of a verdict of the runtime judge: its event, its note, and its feedback.

`createDraft` and `createDraftJudgment` record and explain a verdict the same way (ADR-0045).
"""

from collections.abc import Callable

from app.drafting import JudgeStatus, JudgeVerdict, RegenerationFeedback
from app.platform import EventAttributeValue, EventName, EventRecorder
from app.suggestions.domain.masking import placeholders_in

_MAX_STAFF_NOTE_CHARS = 1_000
_BPS_SCALE = 1_000
_CRITERIA = (
    "factual_grounding",
    "policy_compliance",
    "intent_alignment",
    "completeness",
    "consistency",
)


def record_judged(
    events: EventRecorder,
    event: EventName,
    verdict: JudgeVerdict,
    **attributes: EventAttributeValue,
) -> None:
    """Record the event of a verdict with its status and its five scores in basis points.

    Args:
        events: Where the event is recorded.
        event: `draft.judged`, or `draft.judgment_completed` for a deferred judgment.
        verdict: The verdict after the critical gates.
        **attributes: The time of the judge, and more scalar attributes of the event.
    """
    scores = verdict.scores
    events.record(
        event,
        judge_status=verdict.status.value,
        **attributes,
        factual_grounding_bps=round(scores.factual_grounding * _BPS_SCALE),
        intent_alignment_bps=round(scores.intent_alignment * _BPS_SCALE),
        completeness_bps=round(scores.completeness * _BPS_SCALE),
        consistency_bps=round(scores.consistency * _BPS_SCALE),
        policy_compliance_bps=round(scores.policy_compliance * _BPS_SCALE),
    )


def staff_note_of(verdict: JudgeVerdict, prompt_message: str) -> str | None:
    """Return the note for staff about a verdict other than `PASS`, or None when it is invalid.

    The note names at most two issues; one with a placeholder that the message does not hold
    makes the note invalid (ADR-0010).

    Args:
        verdict: The verdict after the critical gates.
        prompt_message: The masked message that the judge received.

    Returns:
        The note, or None when it would hold a placeholder that the message does not hold.
    """
    if verdict.status is JudgeStatus.INSUFFICIENT:
        base = (
            "Insufficient evidence in retrieved KB or order context "
            "to draft a policy-grounded reply."
        )
    else:
        base = "Judge flagged this draft for staff review before sending."
    detail = "; ".join(verdict.issues[:2])
    note = f"{base} Issues: {detail}" if detail else base
    note = note[:_MAX_STAFF_NOTE_CHARS].strip()
    if not note or not placeholders_in(note) <= placeholders_in(prompt_message):
        return None
    return note


def regeneration_feedback(
    verdict: JudgeVerdict, critical_score_min: float, mask: Callable[[str], str]
) -> RegenerationFeedback:
    """Return what the writer of the one regeneration learns from a `FAIL` verdict.

    Args:
        verdict: The verdict after the critical gates.
        critical_score_min: The lowest score that passes a critical gate.
        mask: Masks a finding of the judge before it goes back to the LLM (SEC-06).

    Returns:
        The criteria below the threshold, and the masked findings.
    """
    scores = verdict.scores
    below = {
        "factual_grounding": scores.factual_grounding < critical_score_min,
        "policy_compliance": (
            scores.policy_compliance < critical_score_min or verdict.critical_policy_violation
        ),
        "intent_alignment": scores.intent_alignment < critical_score_min,
        "completeness": scores.completeness < critical_score_min,
        "consistency": scores.consistency < critical_score_min,
    }
    return RegenerationFeedback(
        failed_criteria=tuple(name for name in _CRITERIA if below[name]),
        issues=tuple(mask(item) for item in verdict.issues),
        unsupported_claims=tuple(mask(item) for item in verdict.unsupported_claims),
    )
