"""The metrics of backend and the ports that record them (LOG-23, LOG-24, LOG-25).

Each metric of the telemetry design has its name here and one typed method on a port, as
`StepTracer` has one method per span attribute (telemetry export and dashboards design,
Metrics, rule 5). The methods are grouped into five small ports by the work that records them,
so a use case depends only on the metrics it records (ARCH-26). Feature code calls a port after
its transaction commits, at the place where it records the matching event, so a rolled-back
action records nothing. Platform
imports no feature (ARCH-19), so the enums of features are typed as `StrEnum`; every
attribute value is still a member of an enumeration in code, never an identifier or text
(LOG-25). `http.server.request.duration` has no method: the FastAPI instrumentation records it.
"""

from enum import StrEnum
from typing import Protocol


class MetricName(StrEnum):
    """The OTLP name of each metric that backend records through the port (LOG-23)."""

    SUGGESTION_DURATION = "supportiq.suggestion.duration"
    PIPELINE_STEP_DURATION = "supportiq.pipeline.step.duration"
    SUGGESTION_OUTCOMES = "supportiq.suggestion.outcomes"
    SUGGESTION_REASON_CODES = "supportiq.suggestion.reason_codes"
    LLM_TOKENS = "supportiq.llm.tokens"
    LLM_COST = "supportiq.llm.cost"
    AI_SERVICE_UNAVAILABLE = "supportiq.ai_service.unavailable"
    STAFF_DECISIONS = "supportiq.staff.decisions"
    STAFF_REASON_CODES = "supportiq.staff.reason_codes"
    TICKET_HANDLING_DURATION = "supportiq.ticket.handling.duration"
    PSEUDONYMIZATION_OUTCOMES = "supportiq.pseudonymization.outcomes"
    MASKING_APPLIED = "supportiq.masking.applied"
    SUGGESTION_JOB_LEASE_EXPIRATIONS = "supportiq.suggestion_job.lease_expirations"


class MetricAttribute(StrEnum):
    """The attribute keys of the metrics, the only keys that the Views keep (LOG-25)."""

    TRIGGER = "trigger"
    DRAFT_STATUS = "draft_status"
    STEP = "step"
    REASON_CODE = "reason_code"
    DIRECTION = "direction"
    DECISION = "decision"
    INTENT = "intent"
    MODE = "mode"
    OUTCOME = "outcome"
    TYPE = "type"


class TokenDirection(StrEnum):
    """Whether LLM tokens were sent to the LLM or received from it."""

    INPUT = "input"
    OUTPUT = "output"


class PseudonymizationOutcome(StrEnum):
    """How the pseudonymization of a message ended."""

    SUCCEEDED = "succeeded"
    FAILED = "failed"


class MaskType(StrEnum):
    """The types of the masks that ai-service applies before an LLM call (ADR-0010)."""

    EMAIL = "email"
    PHONE = "phone"
    CARD = "card"


class PipelineStep(StrEnum):
    """The steps of `step_latencies` in an `ai-service` response."""

    ANALYSIS = "analysis"
    LLM = "llm"
    TOTAL = "total"


class SuggestionMetrics(Protocol):
    """Record the end of the draft part of a suggestion."""

    def record_suggestion_duration(
        self, trigger: StrEnum, draft_status: StrEnum, duration_ms: int
    ) -> None:
        """Record `supportiq.suggestion.duration`, when the draft part of a suggestion ends.

        Args:
            trigger: Why the suggestion was created, a `SuggestionTrigger`.
            draft_status: The final status of the draft part, a `PartStatus`, `cancelled`
                included.
            duration_ms: From the creation of the suggestion to the end of its draft part. The
                metric itself is in seconds, as LOG-23 names its unit.
        """
        ...

    def record_suggestion_outcome(self, draft_status: StrEnum) -> None:
        """Count `supportiq.suggestion.outcomes` once, when the draft part of a suggestion ends.

        Args:
            draft_status: The final status of the draft part, a `PartStatus`, `cancelled`
                included.
        """
        ...

    def record_suggestion_reason_code(self, reason_code: StrEnum) -> None:
        """Count `supportiq.suggestion.reason_codes` once for one AI reason code of a draft part.

        It is recorded when the draft part ends, once per reason code of the part.

        Args:
            reason_code: An `AiReasonCode` of the draft part.
        """
        ...


class AiServiceMetrics(Protocol):
    """Record what a call to ai-service returned, or that it failed."""

    def record_pipeline_step_duration(self, step: PipelineStep, duration_ms: int) -> None:
        """Record `supportiq.pipeline.step.duration`, when an `ai-service` response is stored.

        Args:
            step: A step of `step_latencies` that the response carries.
            duration_ms: The time of the step, in milliseconds.
        """
        ...

    def record_llm_tokens(self, direction: TokenDirection, token_count: int) -> None:
        """Add to `supportiq.llm.tokens`, when a draft response with `llm_usage` is stored.

        Args:
            direction: Input or output tokens.
            token_count: The tokens of the response in that direction, retries included.
        """
        ...

    def record_llm_cost(self, cost_micro_usd: int) -> None:
        """Add to `supportiq.llm.cost`, when a draft response with `llm_usage` is stored.

        Args:
            cost_micro_usd: The cost of the response, in millionths of a US dollar.
        """
        ...

    def record_masks_applied(self, mask_type: MaskType, mask_count: int) -> None:
        """Add to `supportiq.masking.applied`, when a draft response is stored.

        It is recorded once per mask type of `mask_count_by_type`, zero included.

        Args:
            mask_type: The type of the masks.
            mask_count: How many masks of that type ai-service applied.
        """
        ...

    def record_ai_service_unavailable(self) -> None:
        """Count `supportiq.ai_service.unavailable` once, for a call to ai-service that failed.

        It is recorded where `ai_service.call_failed` or `ai_service.contract_violated` is.
        """
        ...


class JobMetrics(Protocol):
    """Record what happens to a suggestion job in the queue."""

    def record_lease_expiration(self) -> None:
        """Count `supportiq.suggestion_job.lease_expirations` once.

        It is recorded where `suggestion_job.lease_expired` is.
        """
        ...


class PseudonymizationMetrics(Protocol):
    """Record how the pseudonymization of a message ended."""

    def record_pseudonymization_outcome(self, outcome: PseudonymizationOutcome) -> None:
        """Count `supportiq.pseudonymization.outcomes` once, when pseudonymizing a message ends.

        Args:
            outcome: Whether the pseudonymization succeeded or failed.
        """
        ...


class StaffMetrics(Protocol):
    """Record the committed actions of staff: decisions and replies."""

    def record_staff_decision(self, decision: StrEnum, intent: StrEnum | None) -> None:
        """Count `supportiq.staff.decisions` once, when a staff decision is committed.

        Args:
            decision: The `DecisionType` of the decision.
            intent: The `IntentLabel` that the decision is about; None when the decision has
                no intent, such as an escalation before any analysis. The decision is still
                counted, without the `intent` attribute (CODE-34).
        """
        ...

    def record_staff_reason_code(self, decision: StrEnum, reason_code: StrEnum) -> None:
        """Count `supportiq.staff.reason_codes` once for one staff reason code of a decision.

        It is recorded when the decision is committed, once per staff reason code.

        Args:
            decision: The `DecisionType` of the decision.
            reason_code: A `StaffReasonCode` of the decision.
        """
        ...

    def record_ticket_handling_duration(self, mode: StrEnum, duration_ms: int) -> None:
        """Record `supportiq.ticket.handling.duration`, when a reply is sent (NFR-11).

        It is recorded only for a ticket whose first view is no later than its reply, as the
        report counts the handling time.

        Args:
            mode: The `HandlingMode` of the ticket.
            duration_ms: From the first view of the ticket to its reply. The metric itself is
                in seconds.
        """
        ...
