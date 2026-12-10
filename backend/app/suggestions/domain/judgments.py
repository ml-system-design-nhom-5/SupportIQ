"""The deferred judgment of a ready draft (ADR-0045, deferred runtime judge design).

When the runtime judge could not finish inside `createDraft`, the draft is stored at once and a
job of backend asks `ai-service` for the verdict later with `createDraftJudgment`. The verdict
is stored once, apart from the draft part, which never changes. Each status except `pass` adds
one warning with a fixed ID, which a reply or a proposal based on the draft acknowledges, so an
acknowledgement of the pending warning never covers a verdict that arrived since.
"""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum
from types import MappingProxyType

from app.suggestions.domain.ai_results import (
    AiWarning,
    Draft,
    DraftReady,
    LlmUsage,
    OrderContext,
    SuggestionRequest,
)
from app.suggestions.domain.labels import AiReasonCode, IntentLabel


class JudgmentStatus(StrEnum):
    """Every status of a deferred judgment, as `draft_judgments.status` holds it.

    `cancelled` is set only by backend, when a newer suggestion supersedes the judgment's own;
    the contract has no such status, so it is shown as `unavailable` (`shown_status`).
    """

    PENDING = "pending"
    PASS = "pass"  # noqa: S105  # a judgment status
    FLAG = "flag"
    FAIL = "fail"
    INSUFFICIENT = "insufficient"
    UNAVAILABLE = "unavailable"
    CANCELLED = "cancelled"


class JudgeVerdict(StrEnum):
    """The verdict of `createDraftJudgment`, after the critical gates (`JudgeVerdict`)."""

    PASS = "pass"  # noqa: S105  # a verdict
    FLAG = "flag"
    FAIL = "fail"
    INSUFFICIENT = "insufficient"


class JudgmentEndCause(StrEnum):
    """Why a deferred judgment ended `unavailable`, as the event `judgment.unavailable` logs it.

    `ai_service_unavailable`: the last attempt timed out, was unreachable, or got a `5xx`.
    `request_refused`: `ai-service` answered `422`, a release mismatch or an unknown citation,
    which a repeat would get again. `contract_violated`: another `4xx`, or an answer outside the
    contract. `attempts_exhausted`: the job was claimed more often than the attempts allow,
    after crashes or storage errors. `input_missing`: the stored request or the ready draft of
    the suggestion is missing, a defect.
    """

    AI_SERVICE_UNAVAILABLE = "ai_service_unavailable"
    REQUEST_REFUSED = "request_refused"
    CONTRACT_VIOLATED = "contract_violated"
    ATTEMPTS_EXHAUSTED = "attempts_exhausted"
    INPUT_MISSING = "input_missing"


# The warning of a `flag` verdict. It also stands for the flag of a draft judged inside
# `createDraft` when the analysis part came from `createAnalysis` (`Suggestion.analysis_warnings`).
FLAG_WARNING = AiWarning("judgment-flag", AiReasonCode.JUDGE_FLAGGED)

# The warning of each status that the console shows; `pass` has none (backend contract 1.7.0,
# `DraftJudgmentView`). The IDs are fixed, so each status has its own.
_WARNING_BY_STATUS: Mapping[JudgmentStatus, AiWarning] = MappingProxyType(
    {
        JudgmentStatus.PENDING: AiWarning("judgment-pending", AiReasonCode.JUDGE_PENDING),
        JudgmentStatus.FLAG: FLAG_WARNING,
        JudgmentStatus.FAIL: AiWarning("judgment-fail", AiReasonCode.JUDGE_REJECTED),
        JudgmentStatus.INSUFFICIENT: AiWarning(
            "judgment-insufficient", AiReasonCode.MISSING_INFORMATION
        ),
        JudgmentStatus.UNAVAILABLE: AiWarning(
            "judgment-unavailable", AiReasonCode.JUDGE_UNAVAILABLE
        ),
    }
)


@dataclass(frozen=True, slots=True, repr=False)
class DraftJudgment:
    """The deferred judgment of a suggestion's ready draft, as stored.

    Attributes:
        status: Its status.
        staff_note: The staff note of the verdict, with placeholders, when the judge wrote
            one. Confidential.
        created_at: When the draft was stored with its judgment pending.
        completed_at: When the judgment left `pending`; absent while it is pending.
        sent_before_verdict_at: When a reply or a proposal based on the draft was first
            stored while the judgment was pending; absent otherwise.
    """

    status: JudgmentStatus
    staff_note: str | None
    created_at: datetime
    completed_at: datetime | None
    sent_before_verdict_at: datetime | None

    @property
    def is_pending(self) -> bool:
        """Tell whether the judgment still waits for its verdict."""
        return self.status is JudgmentStatus.PENDING

    @property
    def shown_status(self) -> JudgmentStatus:
        """Return the status that consumers see: `cancelled` reads as `unavailable`.

        A cancelled judgment never got a verdict, so its draft stays unchecked, which is what
        `unavailable` tells. Only a superseded suggestion has one.
        """
        if self.status is JudgmentStatus.CANCELLED:
            return JudgmentStatus.UNAVAILABLE
        return self.status

    @property
    def warning(self) -> AiWarning | None:
        """Return the warning that a reply or a proposal based on the draft acknowledges."""
        return _WARNING_BY_STATUS.get(self.shown_status)

    def mark_sent_before_verdict(self, moment: datetime) -> DraftJudgment:
        """Return the judgment as a reply or a proposal stored at a moment leaves it.

        Only a pending judgment without a mark gets one, as the store writes it.

        Args:
            moment: When the reply was sent or the proposal submitted.
        """
        if not self.is_pending or self.sent_before_verdict_at is not None:
            return self
        return replace(self, sent_before_verdict_at=moment)

    def was_pending_at(self, moment: datetime) -> bool:
        """Tell whether a reply or a proposal stored at a moment came before the verdict.

        Only a record stored while the judgment was pending marks `sent_before_verdict_at`,
        and the verdict comes after it, so a record is before the verdict when the mark exists
        and the judgment ended after the record, or has not ended.

        Args:
            moment: When the reply was sent or the proposal submitted.
        """
        if self.sent_before_verdict_at is None or moment < self.sent_before_verdict_at:
            return False
        return self.completed_at is None or moment < self.completed_at


@dataclass(frozen=True, slots=True)
class SentDraftJudgment:
    """The deferred judgment of the draft of one reply or proposal (backend contract 1.7.0).

    Attributes:
        status: The status that consumers see.
        is_sent_before_verdict: The reply or proposal was stored while the judgment was
            pending.
        is_review_needed: It was sent before the verdict, and the judgment then ended with
            another status than `pass`.
    """

    status: JudgmentStatus
    is_sent_before_verdict: bool
    is_review_needed: bool


def describe_sent_judgment(judgment: DraftJudgment, stored_at: datetime) -> SentDraftJudgment:
    """Describe the judgment of the draft of a reply or a proposal stored at a moment.

    Args:
        judgment: The judgment of the draft.
        stored_at: When the reply was sent or the proposal submitted.

    Returns:
        The judgment as the reply or proposal view shows it.
    """
    status = judgment.shown_status
    is_sent_before_verdict = judgment.was_pending_at(stored_at)
    is_final = status is not JudgmentStatus.PENDING
    return SentDraftJudgment(
        status=status,
        is_sent_before_verdict=is_sent_before_verdict,
        is_review_needed=is_sent_before_verdict and is_final and status is not JudgmentStatus.PASS,
    )


@dataclass(frozen=True, slots=True, repr=False)
class JudgmentRequest:
    """The body of `createDraftJudgment`: what `createDraft` received and returned.

    It is built from the stored pseudonymized request and the stored draft, so no restored text
    ever leaves backend (SEC-36). Confidential.

    Attributes:
        release_id: The release that produced the draft.
        message: The pseudonymized message that `createDraft` received.
        order_context: The order context that it received, when it received one.
        as_of: The `as_of` that it received.
        intent: The intent of the analysis of the draft outcome.
        is_authority_required: The reason codes of the outcome hold `requires_authority`.
        is_clarification: The reason codes of the outcome hold `missing_information`.
        draft: The draft, with placeholders, unchanged.
    """

    release_id: str
    message: str
    order_context: OrderContext | None
    as_of: datetime
    intent: IntentLabel
    is_authority_required: bool
    is_clarification: bool
    draft: Draft


def build_judgment_request(request: SuggestionRequest, outcome: DraftReady) -> JudgmentRequest:
    """Build the body of `createDraftJudgment` from the stored request and the stored draft.

    Args:
        request: The request that `createDraft` received, as stored.
        outcome: The ready draft outcome, as stored.
    """
    details = outcome.details
    return JudgmentRequest(
        release_id=details.versions.release_id,
        message=request.message,
        order_context=request.order_context,
        as_of=request.as_of,
        intent=details.analysis.intent.label,
        is_authority_required=AiReasonCode.REQUIRES_AUTHORITY in details.reason_codes,
        is_clarification=AiReasonCode.MISSING_INFORMATION in details.reason_codes,
        draft=outcome.draft,
    )


@dataclass(frozen=True, slots=True, repr=False)
class ReceivedJudgment:
    """A verdict of `createDraftJudgment`, as received.

    Attributes:
        verdict: The verdict after the critical gates.
        reason_codes: The reason code that the verdict adds; empty for `pass`.
        staff_note: The staff note, with placeholders, when the judge wrote one. Confidential.
        llm_usage: The LLM usage of the judge call, when the provider reported one.
        evaluation_body: The JSON text of its `evaluation`, stored as received. Confidential.
    """

    verdict: JudgeVerdict
    reason_codes: tuple[AiReasonCode, ...]
    staff_note: str | None
    llm_usage: LlmUsage | None
    evaluation_body: str


@dataclass(frozen=True, slots=True, repr=False)
class JudgmentCompletion:
    """The final state of a judgment, written once.

    Attributes:
        status: Its final status; never `pending`.
        reason_codes: The reason codes of the verdict.
        staff_note: The staff note of the verdict, with placeholders. Confidential.
        llm_usage: The LLM usage of the verdict.
        evaluation_body: The JSON text of the evaluation of the verdict. Confidential.
        completed_at: When it left `pending`.
    """

    status: JudgmentStatus
    reason_codes: tuple[AiReasonCode, ...]
    staff_note: str | None
    llm_usage: LlmUsage | None
    evaluation_body: str | None
    completed_at: datetime


def build_verdict_completion(
    received: ReceivedJudgment, completed_at: datetime
) -> JudgmentCompletion:
    """Describe the final state that a verdict writes.

    Args:
        received: The verdict as received.
        completed_at: When it arrived.
    """
    return JudgmentCompletion(
        status=JudgmentStatus(received.verdict.value),
        reason_codes=received.reason_codes,
        staff_note=received.staff_note,
        llm_usage=received.llm_usage,
        evaluation_body=received.evaluation_body,
        completed_at=completed_at,
    )


def build_ended_completion(status: JudgmentStatus, completed_at: datetime) -> JudgmentCompletion:
    """Describe a judgment that ends without a verdict: `unavailable` or `cancelled`.

    Args:
        status: `unavailable` or `cancelled`.
        completed_at: When backend ended it.
    """
    return JudgmentCompletion(
        status=status,
        reason_codes=(),
        staff_note=None,
        llm_usage=None,
        evaluation_body=None,
        completed_at=completed_at,
    )
