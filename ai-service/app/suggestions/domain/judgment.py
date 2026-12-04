"""The deferred judgment of a draft: its request, its result, and its errors (ADR-0045).

`createDraft` returns a draft with a pending judgment when the runtime judge could not finish
within the budget. `createDraftJudgment` judges that draft later, without state: the request
repeats what `createDraft` received, and the draft it returned, unchanged. It never
regenerates the draft, and the verdict is a suggestion for staff (FR-04).
"""

from dataclasses import dataclass
from datetime import datetime
from typing import ClassVar

from app.drafting import JudgeStatus
from app.platform import AiServiceError, ErrorCode, InvalidRequestError
from app.suggestions.domain.analysis import ReasonCode
from app.suggestions.domain.draft import Draft, LlmUsage
from app.suggestions.domain.request import IntentName, OrderFacts
from app.suggestions.domain.trace import JudgeEvaluation


@dataclass(frozen=True, slots=True)
class DraftJudgmentInput:
    """What `createDraftJudgment` receives, after the interface layer validated it.

    It carries no ticket ID, no customer identity, and no staff identity (SEC-04).

    Attributes:
        release_id: The release that produced the draft.
        message: The pseudonymized message that `createDraft` received. Confidential.
        as_of: The `as_of` that `createDraft` received, in UTC.
        intent: The intent of the analysis of the draft outcome.
        is_authority_required: Whether the draft outcome required authority (FR-06).
        is_clarification: Whether the draft asks the customer for missing information.
        draft: The draft that `createDraft` returned. Confidential.
        order_facts: The order context that `createDraft` received; None when it had none.
    """

    release_id: str
    message: str
    as_of: datetime
    intent: IntentName
    is_authority_required: bool
    is_clarification: bool
    draft: Draft
    order_facts: OrderFacts | None = None


@dataclass(frozen=True, slots=True)
class DraftJudgmentResult:
    """The verdict of a deferred judgment, after the critical gates.

    Attributes:
        verdict: The verdict.
        reason_codes: Empty for `PASS`, else the one code that the verdict adds.
        evaluation: The evaluation of the draft by the judge.
        staff_note: A note for staff only; None for `PASS`, when the judge named no issue, or
            when the note would hold a placeholder that the message does not hold (ADR-0010).
        llm_usage: What the judge call used; None when the provider reported nothing.
    """

    verdict: JudgeStatus
    reason_codes: tuple[ReasonCode, ...]
    evaluation: JudgeEvaluation
    staff_note: str | None = None
    llm_usage: LlmUsage | None = None


class ReleaseMismatchError(InvalidRequestError):
    """The draft belongs to another release than the loaded one (ADR-0045)."""

    def __init__(self) -> None:
        """Build the error with the detail of the contract's example."""
        super().__init__("The release_id is not the release that ai-service serves.")


class UnmatchedCitationError(InvalidRequestError):
    """A citation of the draft matches no source that the release finds for the request."""

    def __init__(self) -> None:
        """Build the error with its fixed detail, which names no citation and no snippet."""
        super().__init__(
            "A citation of the draft is not among the sources that the release finds for the "
            "message, the as_of, and the intent."
        )


class JudgeUnavailableError(AiServiceError):
    """The judge call of a deferred judgment failed technically, so there is no verdict.

    The judgment step records the one event of the failure, with its reason code, before it
    raises this error (ERR-05). `backend` repeats the judgment within the attempts of its job.
    """

    code: ClassVar[ErrorCode] = ErrorCode.NOT_READY
    is_recorded_where_raised: ClassVar[bool] = True

    def __init__(self) -> None:
        """Build the error with the detail of the contract's example."""
        super().__init__("The runtime judge did not return a verdict.")
