"""What the metrics of suggestions record once a result is committed (LOG-24).

The draft part of a suggestion ends once: in the job runner, with a result or `unavailable`,
or in the starter, `cancelled` by a newer suggestion. Its end counts one outcome and each AI
reason code in metrics of their own, so a sum by status counts each suggestion once, as the
report does (telemetry export and dashboards design, Metrics, rule 3).
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from app.platform import AiServiceMetrics, MaskType, PipelineStep, SuggestionMetrics, TokenDirection
from app.suggestions.domain import (
    AiReasonCode,
    DraftOutcomeDetails,
    PartCompletion,
    PartStatus,
    StepLatencies,
    Suggestion,
    SuggestionTrigger,
)

_ONE_MILLISECOND = timedelta(milliseconds=1)


@dataclass(frozen=True, slots=True)
class DraftPartEnd:
    """The end of the draft part of a suggestion, as its metrics count it.

    Attributes:
        trigger: Why the suggestion was created.
        status: The final status of the draft part, `cancelled` included.
        reason_codes: The AI reason codes of the draft part; none for `cancelled`.
        created_at: When the suggestion was created.
        ended_at: When the draft part left `pending`.
    """

    trigger: SuggestionTrigger
    status: PartStatus
    reason_codes: tuple[AiReasonCode, ...]
    created_at: datetime
    ended_at: datetime


def build_draft_part_end(suggestion: Suggestion, draft: PartCompletion) -> DraftPartEnd:
    """Describe the end of a suggestion's draft part from the completion that stores it.

    Args:
        suggestion: The suggestion, for its trigger and its creation time.
        draft: The completion of its draft part.
    """
    return DraftPartEnd(
        trigger=suggestion.trigger,
        status=draft.status,
        reason_codes=draft.reason_codes,
        created_at=suggestion.created_at,
        ended_at=draft.completed_at,
    )


def record_draft_part_end(metrics: SuggestionMetrics, end: DraftPartEnd) -> None:
    """Record the outcome, the AI reason codes, and the duration of a committed draft part end.

    Args:
        metrics: Where the metrics are recorded.
        end: The end of the draft part.
    """
    metrics.record_suggestion_outcome(end.status)
    for reason_code in end.reason_codes:
        metrics.record_suggestion_reason_code(reason_code)
    duration_ms = (end.ended_at - end.created_at) // _ONE_MILLISECOND
    metrics.record_suggestion_duration(end.trigger, end.status, duration_ms)


def record_step_latencies(metrics: AiServiceMetrics, latencies: StepLatencies) -> None:
    """Record the time of each step that a stored `ai-service` response carries.

    Args:
        metrics: Where the metrics are recorded.
        latencies: The `step_latencies` of the response; `llm` only when the LLM was called.
    """
    metrics.record_pipeline_step_duration(PipelineStep.ANALYSIS, latencies.analysis_ms)
    if latencies.llm_ms is not None:
        metrics.record_pipeline_step_duration(PipelineStep.LLM, latencies.llm_ms)
    metrics.record_pipeline_step_duration(PipelineStep.TOTAL, latencies.total_ms)


def record_draft_response(metrics: AiServiceMetrics, details: DraftOutcomeDetails) -> None:
    """Record the steps, the LLM usage, and the masks of a stored draft response.

    Args:
        metrics: Where the metrics are recorded.
        details: The fields of the draft outcome; the LLM usage only when the LLM answered.
    """
    record_step_latencies(metrics, details.step_latencies)
    usage = details.llm_usage
    if usage is not None:
        metrics.record_llm_tokens(TokenDirection.INPUT, usage.input_token_count)
        metrics.record_llm_tokens(TokenDirection.OUTPUT, usage.output_token_count)
        metrics.record_llm_cost(usage.cost_micro_usd)
    masks = details.mask_counts
    metrics.record_masks_applied(MaskType.EMAIL, masks.email)
    metrics.record_masks_applied(MaskType.PHONE, masks.phone)
    metrics.record_masks_applied(MaskType.CARD, masks.card)
