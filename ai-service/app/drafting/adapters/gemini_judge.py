"""The Gemini client for runtime LLM-as-a-Judge evaluation."""

import json
from typing import Annotated

import httpx
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictStr,
    ValidationError,
    model_validator,
)

from app.drafting.adapters.gemini_transport import (
    GeminiCallError,
    GeminiFailure,
    GeminiOptions,
    generation_config,
    post_generate_content,
)
from app.drafting.domain import (
    InsufficiencyType,
    JudgeCallError,
    JudgeFailure,
    JudgeRequest,
    JudgeScores,
    JudgeStatus,
    JudgeVerdict,
)
from app.platform import Clock

_MAX_ISSUES = 5
_MAX_ISSUE_CHARS = 160
_MISSING_INSUFFICIENCY_TYPE = "insufficiency_type is required when status is INSUFFICIENT"

_JUDGE_RESPONSE_SCHEMA: dict[str, object] = {
    "type": "OBJECT",
    "properties": {
        "status": {
            "type": "STRING",
            "enum": ["PASS", "FLAG", "FAIL", "INSUFFICIENT"],
        },
        "insufficiency_type": {
            "type": "STRING",
            "enum": ["missing_source_evidence", "missing_customer_info"],
            "nullable": True,
        },
        "scores": {
            "type": "OBJECT",
            "properties": {
                "factual_grounding": {"type": "NUMBER"},
                "intent_alignment": {"type": "NUMBER"},
                "completeness": {"type": "NUMBER"},
                "consistency": {"type": "NUMBER"},
                "policy_compliance": {"type": "NUMBER"},
            },
            "required": [
                "factual_grounding",
                "intent_alignment",
                "completeness",
                "consistency",
                "policy_compliance",
            ],
        },
        "critical_policy_violation": {"type": "BOOLEAN"},
        "issues": {"type": "ARRAY", "items": {"type": "STRING"}},
        "unsupported_claims": {"type": "ARRAY", "items": {"type": "STRING"}},
    },
    "required": [
        "status",
        "scores",
        "critical_policy_violation",
        "issues",
        "unsupported_claims",
    ],
}


class _ScoresOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    factual_grounding: Annotated[float, Field(ge=0.0, le=1.0)]
    intent_alignment: Annotated[float, Field(ge=0.0, le=1.0)]
    completeness: Annotated[float, Field(ge=0.0, le=1.0)]
    consistency: Annotated[float, Field(ge=0.0, le=1.0)]
    policy_compliance: Annotated[float, Field(ge=0.0, le=1.0)]


class _JudgeOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: JudgeStatus
    insufficiency_type: InsufficiencyType | None = None
    scores: _ScoresOutput
    critical_policy_violation: StrictBool
    issues: list[StrictStr] = Field(default_factory=list, max_length=_MAX_ISSUES)
    unsupported_claims: list[StrictStr] = Field(default_factory=list, max_length=_MAX_ISSUES)

    @model_validator(mode="after")
    def _validate_insufficiency(self) -> "_JudgeOutput":
        if self.status is JudgeStatus.INSUFFICIENT and self.insufficiency_type is None:
            raise ValueError(_MISSING_INSUFFICIENCY_TYPE)
        return self


class GeminiJudgeClient:
    """Implement `DraftJudge` with a single-attempt structured Gemini call."""

    def __init__(
        self,
        http_client: httpx.Client,
        options: GeminiOptions,
        judge_instructions: str,
        clock: Clock,
    ) -> None:
        """Keep the egress-allow-listed HTTP client, options, judge instructions, and clock."""
        self._http = http_client
        self._options = options
        self._instructions = judge_instructions
        self._clock = clock

    @property
    def model_name(self) -> str:
        """The configured Gemini judge model name."""
        return self._options.model

    def evaluate(self, request: JudgeRequest, timeout_seconds: float) -> JudgeVerdict:
        """Evaluate one draft and return a validated `JudgeVerdict`.

        Raises:
            JudgeCallError: On timeout, provider error, or invalid structured output.
        """
        if timeout_seconds <= 0:
            raise JudgeCallError(JudgeFailure.BUDGET_EXCEEDED)
        try:
            text, usage = post_generate_content(
                self._http,
                self._options,
                self._clock,
                self._payload(request),
                timeout_seconds,
            )
        except GeminiCallError as error:
            failure = (
                JudgeFailure.INVALID_OUTPUT
                if error.failure is GeminiFailure.INVALID_OUTPUT
                else JudgeFailure.UNAVAILABLE
            )
            retryable = error.failure.retryable and (
                error.failure is not GeminiFailure.RATE_LIMITED
                or error.retry_after_seconds is not None
            )
            raise JudgeCallError(
                failure,
                error.usage,
                retryable=retryable,
                retry_after_seconds=error.retry_after_seconds,
                retry_forbidden=error.retry_forbidden,
            ) from error
        try:
            output = _JudgeOutput.model_validate_json(text)
        except ValidationError as error:
            raise JudgeCallError(JudgeFailure.INVALID_OUTPUT, usage) from error
        return JudgeVerdict(
            status=output.status,
            scores=JudgeScores(
                factual_grounding=output.scores.factual_grounding,
                intent_alignment=output.scores.intent_alignment,
                completeness=output.scores.completeness,
                consistency=output.scores.consistency,
                policy_compliance=output.scores.policy_compliance,
            ),
            critical_policy_violation=output.critical_policy_violation,
            insufficiency_type=output.insufficiency_type,
            issues=tuple(item.strip()[:_MAX_ISSUE_CHARS] for item in output.issues if item.strip()),
            unsupported_claims=tuple(
                item.strip()[:_MAX_ISSUE_CHARS]
                for item in output.unsupported_claims
                if item.strip()
            ),
            usage=usage,
        )

    def _payload(self, request: JudgeRequest) -> dict[str, object]:
        data = {
            "message": request.message,
            "intent": request.intent,
            "requires_authority": request.requires_authority,
            "draft": {
                "text": request.draft_text,
                "cited_source_ids": list(request.cited_source_ids),
                "is_clarification": request.is_clarification,
            },
            "policy_sources": [
                {
                    "source_id": source.source_id,
                    "document_id": source.document_id,
                    "version": source.version,
                    "title": source.title,
                    "text": source.snippet,
                }
                for source in request.policy_sources
            ],
            "order_facts": [
                {"source_id": fact.source_id, "field": fact.field, "value": fact.value}
                for fact in request.order_facts
            ],
        }
        return {
            "systemInstruction": {"parts": [{"text": self._instructions}]},
            "contents": [
                {
                    "role": "user",
                    "parts": [
                        {"text": json.dumps(data, ensure_ascii=False, separators=(",", ":"))}
                    ],
                }
            ],
            "generationConfig": generation_config(self._options, _JUDGE_RESPONSE_SCHEMA),
        }
