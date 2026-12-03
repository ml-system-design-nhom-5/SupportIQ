"""The record of one drafting call: its pipeline trace and the evaluation of the runtime judge.

These are the domain forms of `PipelineTrace` and `JudgeEvaluation` of the contract; `api/`
maps them to the contract models (ARCH-15). They never hold a message, a prompt, or the text of
a draft: a rejected draft is never shown (ESC-05), so only its length is kept, and nothing of
the message or the draft is logged or returned for debugging (LOG-29).
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from types import MappingProxyType

from app.drafting import InsufficiencyType, JudgeScores, JudgeStatus, RegenerationFeedback
from app.suggestions.domain.analysis import ReasonCode


class StageId(StrEnum):
    """A stage of the pipeline, in the order in which the stages run."""

    TEXT_NORMALIZATION = "text_normalization"
    DISTILBERT_INFERENCE = "distilbert_inference"
    INTENT_CLASSIFICATION = "intent_classification"
    KNOWLEDGE_RETRIEVAL = "knowledge_retrieval"
    DRAFT_GENERATION = "draft_generation"
    GROUNDING_VALIDATION = "grounding_validation"
    LLM_JUDGE = "llm_judge"
    CRITICAL_GATES = "critical_gates"
    REGENERATION = "regeneration"
    FINAL_DECISION = "final_decision"


class StageStatus(StrEnum):
    """Whether a stage ran and how it ended."""

    SUCCESS = "success"
    FAILED = "failed"
    SKIPPED = "skipped"
    NOT_EXECUTED = "not_executed"


class SkipReason(StrEnum):
    """Why a stage did not run."""

    ROUTING_DID_NOT_RECOMMEND_A_DRAFT = "routing_did_not_recommend_a_draft"
    NO_DRAFT_TO_CHECK = "no_draft_to_check"
    NO_DRAFT_TO_JUDGE = "no_draft_to_judge"
    NO_EVALUATION_TO_GATE = "no_evaluation_to_gate"
    NO_REGENERATION_NEEDED = "no_regeneration_needed"


# One recorded value of a stage: a label, a count, a version, a score, a flag, or labels.
type TraceValue = str | int | float | bool | tuple[str, ...]
_NO_VALUES: Mapping[str, TraceValue] = MappingProxyType({})


@dataclass(frozen=True, slots=True)
class TraceStage:
    """One stage of the trace.

    Attributes:
        stage_id: The stage.
        name: The name of the stage for people.
        status: Whether it ran and how it ended.
        duration_ms: Its time; 0 when it did not run.
        inputs: What it received, never a message, a prompt, or a draft.
        outputs: What it produced, never a draft.
        failure_reason_code: Why it failed; set exactly when `status` is `failed`.
        skip_reason: Why it did not run; set exactly when it did not run.
    """

    stage_id: StageId
    name: str
    status: StageStatus
    duration_ms: int
    inputs: Mapping[str, TraceValue] = field(default=_NO_VALUES)
    outputs: Mapping[str, TraceValue] = field(default=_NO_VALUES)
    failure_reason_code: ReasonCode | None = None
    skip_reason: SkipReason | None = None


@dataclass(frozen=True, slots=True)
class StageDurations:
    """The time of each part of the call, so the time of the judge is never counted twice."""

    classification_ms: int
    retrieval_ms: int
    writer_ms: int
    grounding_validation_ms: int
    judge_ms: int
    regeneration_ms: int
    total_ms: int


@dataclass(frozen=True, slots=True)
class PipelineTrace:
    """The stages of one drafting call, every stage in its place whether it ran or not."""

    total_duration_ms: int
    stages: tuple[TraceStage, ...]
    stage_durations: StageDurations


class FinalDecision(StrEnum):
    """What the pipeline did after the evaluation of the judge."""

    DRAFT_READY = "draft_ready"
    ABSTAINED = "abstained"
    JUDGE_REJECTED = "judge_rejected"
    LLM_UNAVAILABLE = "llm_unavailable"


class AttemptOutcome(StrEnum):
    """The verdict of a regenerated draft, or that it never reached the judge."""

    PASS = "pass"  # noqa: S105  # a verdict, not a password
    FLAG = "flag"
    FAIL = "fail"
    INSUFFICIENT = "insufficient"
    NOT_EVALUATED = "not_evaluated"

    @classmethod
    def of(cls, status: JudgeStatus) -> "AttemptOutcome":
        """Return the outcome of a verdict.

        Args:
            status: The verdict after the critical gates.

        Returns:
            The outcome with the same name.
        """
        return cls(status.value.lower())


@dataclass(frozen=True, slots=True)
class SubsequentEvaluation:
    """The evaluation of a regenerated draft."""

    verdict: JudgeStatus
    has_critical_policy_violation: bool
    can_pass_critical_gates: bool
    issues: tuple[str, ...]
    unsupported_claims: tuple[str, ...]
    execution_duration_ms: int


@dataclass(frozen=True, slots=True)
class RegenerationAttempt:
    """One regeneration that a `FAIL` verdict started.

    Attributes:
        attempt_number: The number of the attempt, from 1.
        original_draft_char_count: The length of the rejected draft; never its text (ESC-05).
        judge_feedback: What the judge told the writer.
        regenerated_draft_char_count: The length of the regenerated draft; None when the writer
            produced no draft that passed the grounding check.
        subsequent_evaluation: The evaluation of the regenerated draft; None when it never
            reached the judge.
        final_outcome: Its verdict, or `not_evaluated`.
    """

    attempt_number: int
    original_draft_char_count: int
    judge_feedback: RegenerationFeedback
    regenerated_draft_char_count: int | None = None
    subsequent_evaluation: SubsequentEvaluation | None = None
    final_outcome: AttemptOutcome = AttemptOutcome.NOT_EVALUATED


@dataclass(frozen=True, slots=True)
class JudgeEvaluation:
    """The evaluation of the last draft of one call by the runtime judge."""

    provider: str
    model: str
    verdict: JudgeStatus
    initial_verdict: JudgeStatus
    scores: JudgeScores
    has_critical_policy_violation: bool
    can_pass_critical_gates: bool
    regeneration_count: int
    execution_duration_ms: int
    evaluated_at: datetime
    final_decision: FinalDecision
    insufficiency_type: InsufficiencyType | None = None
    issues: tuple[str, ...] = ()
    unsupported_claims: tuple[str, ...] = ()
    regeneration_attempts: tuple[RegenerationAttempt, ...] = ()

    @property
    def has_critical_gate_override(self) -> bool:
        """Whether the critical gates changed the verdict that the judge returned."""
        return self.initial_verdict is not self.verdict
