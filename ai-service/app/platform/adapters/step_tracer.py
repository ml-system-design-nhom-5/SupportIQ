"""The span and the duration of each pipeline step, with the providers of the process (LOG-20).

Each step span carries the release and the version of each asset, so a trace names what produced
it (LOG-21, ARCH-39), and its duration is recorded in `supportiq.pipeline.step.duration` with
the step name as its only attribute (LOG-25). The telemetry setup module drops every attribute
outside `STEP_SPAN_ATTRIBUTES` before a span leaves the process.
"""

import time
from collections.abc import Generator, Mapping, Sequence
from contextlib import contextmanager
from enum import StrEnum
from types import MappingProxyType

from opentelemetry import trace
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.trace import Status, StatusCode

from app.platform import (
    MILLISECONDS_PER_SECOND,
    STEP_DURATION_METRIC,
    STEP_METRIC_ATTRIBUTE,
    SpanCount,
    SpanName,
    StepOutcome,
)
from app.platform.domain.tracing import (
    COST_MICRO_USD_ATTRIBUTE,
    INPUT_TOKENS_ATTRIBUTE,
    OUTCOME_STATUS_ATTRIBUTE,
    OUTPUT_TOKENS_ATTRIBUTE,
    REASON_CODES_ATTRIBUTE,
)

_INSTRUMENTATION_NAME = "app.pipeline"
_STEP_DURATION_UNIT = "ms"
_STEP_DURATION_DESCRIPTION = "The duration of one step of the pipeline of ai-service"
# Reason codes become one scalar, in the order of the contract, as in the events (LOG-10).
_REASON_CODE_SEPARATOR = ","
# The buckets of `supportiq.pipeline.step.duration` in backend, which emits the same metric, so
# the p50 and p95 of both read the same way on one panel.
STEP_DURATION_BUCKETS_MS: tuple[float, ...] = (
    50,
    100,
    250,
    500,
    1_000,
    2_000,
    3_000,
    4_000,
    6_000,
    8_000,
    10_000,
    12_000,
    15_000,
    20_000,
)


class OpenTelemetryStepTracer:
    """Implement the `StepTracer` port with the tracer and meter providers of the process."""

    def __init__(
        self,
        tracer_provider: TracerProvider,
        meter_provider: MeterProvider,
        release_attributes: Mapping[str, str],
    ) -> None:
        """Create the tracer and the histogram of the steps.

        Args:
            tracer_provider: The provider of the step spans.
            meter_provider: The provider of the step durations.
            release_attributes: The release ID and the version of each asset of the release
                that the replica serves, set on every step span.
        """
        self._tracer = tracer_provider.get_tracer(_INSTRUMENTATION_NAME)
        self._durations = meter_provider.get_meter(_INSTRUMENTATION_NAME).create_histogram(
            STEP_DURATION_METRIC,
            unit=_STEP_DURATION_UNIT,
            description=_STEP_DURATION_DESCRIPTION,
            explicit_bucket_boundaries_advisory=STEP_DURATION_BUCKETS_MS,
        )
        self._release_attributes = MappingProxyType(dict(release_attributes))

    @contextmanager
    def step(self, name: SpanName) -> Generator[None]:
        """Run a step in a span of its own and record its duration (LOG-20).

        An exception that leaves the step marks the span as failed with an exception event;
        the redaction keeps only its error type (LOG-22).

        Yields:
            Nothing.
        """
        started = time.monotonic()
        try:
            with self._tracer.start_as_current_span(
                name.value, attributes=self._release_attributes
            ):
                yield
        finally:
            duration_ms = (time.monotonic() - started) * MILLISECONDS_PER_SECOND
            self._durations.record(duration_ms, {STEP_METRIC_ATTRIBUTE: name.value})

    def record_count(self, count: SpanCount, value: int) -> None:
        """Set one count on the span of the current step.

        Args:
            count: What is counted.
            value: The number.
        """
        trace.get_current_span().set_attribute(count.value, value)

    def record_outcome(self, status: StrEnum, reason_codes: Sequence[str] = ()) -> None:
        """Set the outcome status of the current step, and its reason codes when it has any.

        Args:
            status: The status, of a closed set.
            reason_codes: The reason codes of the contract, in order.
        """
        span = trace.get_current_span()
        span.set_attribute(OUTCOME_STATUS_ATTRIBUTE, status.value)
        if reason_codes:
            span.set_attribute(REASON_CODES_ATTRIBUTE, _REASON_CODE_SEPARATOR.join(reason_codes))

    def record_failure(self, reason_code: str) -> None:
        """Mark the span of the current step as failed, with its reason code (LOG-22).

        Args:
            reason_code: The reason code of the contract.
        """
        self.record_outcome(StepOutcome.FAILED, (reason_code,))
        trace.get_current_span().set_status(Status(StatusCode.ERROR))

    def record_llm_usage(self, input_tokens: int, output_tokens: int, cost_micro_usd: int) -> None:
        """Set the tokens and the cost of the LLM call of the current step (LOG-21).

        Args:
            input_tokens: The input tokens.
            output_tokens: The output tokens.
            cost_micro_usd: Their cost, in integer micro-dollars.
        """
        span = trace.get_current_span()
        span.set_attribute(INPUT_TOKENS_ATTRIBUTE, input_tokens)
        span.set_attribute(OUTPUT_TOKENS_ATTRIBUTE, output_tokens)
        span.set_attribute(COST_MICRO_USD_ATTRIBUTE, cost_micro_usd)
