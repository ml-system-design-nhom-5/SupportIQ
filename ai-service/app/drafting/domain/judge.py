"""Domain types and port for the runtime LLM-as-a-Judge evaluator."""

from dataclasses import dataclass, replace
from enum import StrEnum
from typing import ClassVar, Protocol

from app.drafting.domain.llm_call import OrderFact, PolicySource, TokenUsage
from app.platform import AiServiceError, ErrorCode


class JudgeStatus(StrEnum):
    """Categorical evaluation verdict returned by `DraftJudge`."""

    PASS = "PASS"  # noqa: S105  # an evaluation status
    FLAG = "FLAG"
    FAIL = "FAIL"
    INSUFFICIENT = "INSUFFICIENT"


class InsufficiencyType(StrEnum):
    """Why `DraftJudge` returned `INSUFFICIENT`."""

    MISSING_SOURCE_EVIDENCE = "missing_source_evidence"
    MISSING_CUSTOMER_INFO = "missing_customer_info"


@dataclass(frozen=True, slots=True)
class JudgeScores:
    """Per-criterion scores from 0.0 to 1.0."""

    factual_grounding: float
    intent_alignment: float
    completeness: float
    consistency: float
    policy_compliance: float


@dataclass(frozen=True, slots=True)
class RegenerationFeedback:
    """Structured evaluator findings passed to `DraftWriter` on `FAIL`."""

    failed_criteria: tuple[str, ...]
    issues: tuple[str, ...]
    unsupported_claims: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class JudgeRequest:
    """Inputs sent to `DraftJudge` to evaluate one generated draft."""

    message: str
    intent: str
    draft_text: str
    cited_source_ids: tuple[str, ...]
    is_clarification: bool
    policy_sources: tuple[PolicySource, ...]
    order_facts: tuple[OrderFact, ...]
    requires_authority: bool


@dataclass(frozen=True, slots=True)
class JudgeVerdict:
    """Validated structured output from `DraftJudge`."""

    status: JudgeStatus
    scores: JudgeScores
    critical_policy_violation: bool
    insufficiency_type: InsufficiencyType | None = None
    issues: tuple[str, ...] = ()
    unsupported_claims: tuple[str, ...] = ()
    usage: TokenUsage | None = None


def apply_critical_gates(verdict: JudgeVerdict, critical_score_min: float) -> JudgeVerdict:
    """Enforce non-compensable critical gates on factual grounding and policy compliance."""
    if verdict.status is JudgeStatus.INSUFFICIENT:
        if verdict.critical_policy_violation:
            return replace(verdict, status=JudgeStatus.FAIL, insufficiency_type=None)
        return verdict
    if (
        verdict.critical_policy_violation
        or verdict.scores.factual_grounding < critical_score_min
        or verdict.scores.policy_compliance < critical_score_min
    ):
        return replace(verdict, status=JudgeStatus.FAIL, insufficiency_type=None)
    return verdict


class JudgeFailure(StrEnum):
    """Technical failure reasons when `DraftJudge` cannot produce a valid verdict."""

    UNAVAILABLE = "llm_unavailable"
    INVALID_OUTPUT = "llm_invalid_output"
    BUDGET_EXCEEDED = "budget_exceeded"


class JudgeCallError(AiServiceError):
    """Raised when `DraftJudge` fails technically; callers must fail closed."""

    code: ClassVar[ErrorCode] = ErrorCode.INTERNAL_ERROR

    def __init__(
        self,
        failure: JudgeFailure,
        usage: TokenUsage | None = None,
        *,
        retryable: bool = False,
        retry_after_seconds: float | None = None,
        retry_forbidden: bool = False,
    ) -> None:
        """Build the error with a detail naming only the failure category and retry metadata."""
        super().__init__(failure.value)
        self.failure = failure
        self.usage = usage
        self.retryable = retryable
        self.retry_after_seconds = retry_after_seconds
        self.retry_forbidden = retry_forbidden


class DraftJudge(Protocol):
    """Port of the runtime LLM-as-a-Judge evaluator."""

    @property
    def model_name(self) -> str:
        """The underlying judge model identifier."""
        ...

    def evaluate(self, request: JudgeRequest, timeout_seconds: float) -> JudgeVerdict:
        """Evaluate a draft against the customer message, intent, evidence, and policies."""
        ...
