"""The port for the span of each pipeline step, its names, and its attributes (LOG-20, LOG-21).

Every name and every attribute is a closed set here, so a step span carries only Internal data:
the release and the asset versions, counts, outcome statuses, reason codes, token counts, and
cost, never a text of the message, the KB, the prompt, or the draft (LOG-29). The telemetry
setup module keeps only `STEP_SPAN_ATTRIBUTES` and the attributes of the HTTP server
instrumentation before a span leaves the process (ADR-0039, Content, statement 2).
"""

from collections.abc import Sequence
from contextlib import AbstractContextManager
from enum import StrEnum
from typing import Protocol


class SpanName(StrEnum):
    """The steps of ai-service that have a span of their own (LOG-20).

    `judge_draft` and `regenerate_draft` are the runtime judge of ADR-0038, the stage
    `llm_judge` of the pipeline trace (ADR-0039, Content, statement 1).
    """

    CLASSIFY_INTENT = "classify_intent"
    RETRIEVE_DOCUMENTS = "retrieve_documents"
    FILTER_VALID_DOCUMENTS = "filter_valid_documents"
    RERANK_DOCUMENTS = "rerank_documents"
    ROUTE_TICKET = "route_ticket"
    MASK_PERSONAL_DATA = "mask_personal_data"
    GENERATE_DRAFT = "generate_draft"
    CHECK_PLACEHOLDERS = "check_placeholders"
    CHECK_GROUNDING = "check_grounding"
    JUDGE_DRAFT = "judge_draft"
    REGENERATE_DRAFT = "regenerate_draft"


class SpanCount(StrEnum):
    """The counts that a step span may carry (LOG-21): numbers of things, never their values."""

    CANDIDATE_COUNT = "candidate_count"
    DOCUMENT_COUNT = "document_count"
    SEGMENT_COUNT = "segment_count"
    CITATION_COUNT = "citation_count"
    MASK_COUNT = "mask_count"


class StepOutcome(StrEnum):
    """The outcome of a step that has no status of its own, such as a check."""

    PASSED = "passed"
    FAILED = "failed"


# The attributes that every step span carries: the release and the version of each asset.
RELEASE_ATTRIBUTES = frozenset(
    {
        "release_id",
        "model_version",
        "kb_version",
        "mapping_version",
        "prompt_version",
        "routing_version",
        "index_version",
    }
)
OUTCOME_STATUS_ATTRIBUTE = "outcome_status"
REASON_CODES_ATTRIBUTE = "reason_codes"
# The OpenTelemetry conventions of generative AI, and the cost in integer micro-dollars (LOG-21).
INPUT_TOKENS_ATTRIBUTE = "gen_ai.usage.input_tokens"
OUTPUT_TOKENS_ATTRIBUTE = "gen_ai.usage.output_tokens"
COST_MICRO_USD_ATTRIBUTE = "supportiq.llm.cost_micro_usd"
# Every attribute that a step span may carry, and that the redaction keeps.
STEP_SPAN_ATTRIBUTES = frozenset(
    {
        *RELEASE_ATTRIBUTES,
        *(count.value for count in SpanCount),
        OUTCOME_STATUS_ATTRIBUTE,
        REASON_CODES_ATTRIBUTE,
        INPUT_TOKENS_ATTRIBUTE,
        OUTPUT_TOKENS_ATTRIBUTE,
        COST_MICRO_USD_ATTRIBUTE,
    }
)
# The metric of the duration of each step, in milliseconds, with the step name as its only
# attribute (LOG-24; telemetry export and dashboards design, Metrics).
STEP_DURATION_METRIC = "supportiq.pipeline.step.duration"
STEP_METRIC_ATTRIBUTE = "step"


class StepTracer(Protocol):
    """Run each step of the pipeline in a span of its own, and describe its outcome."""

    def step(self, name: SpanName) -> AbstractContextManager[None]:
        """Open the span of a step, under the current span.

        Returns:
            The context that holds the span. Its duration is also recorded in
            `supportiq.pipeline.step.duration`, by step name.
        """
        ...

    def record_count(self, count: SpanCount, value: int) -> None:
        """Set one count on the span of the current step.

        Args:
            count: What is counted.
            value: The number.
        """
        ...

    def record_outcome(self, status: StrEnum, reason_codes: Sequence[str] = ()) -> None:
        """Set the outcome of the current step: a status of a closed set, and its reason codes.

        Args:
            status: The status, such as a routing recommendation or a judge verdict.
            reason_codes: The reason codes of the contract that explain it, in order.
        """
        ...

    def record_failure(self, reason_code: str) -> None:
        """Mark the span of the current step as failed, with its reason code (LOG-22).

        Args:
            reason_code: The reason code of the contract, such as `llm_unavailable`.
        """
        ...

    def record_llm_usage(self, input_tokens: int, output_tokens: int, cost_micro_usd: int) -> None:
        """Set the tokens and the cost of the LLM call of the current step (LOG-21).

        Args:
            input_tokens: The input tokens, retries included.
            output_tokens: The output tokens, thinking tokens included.
            cost_micro_usd: Their cost, in integer micro-dollars.
        """
        ...
