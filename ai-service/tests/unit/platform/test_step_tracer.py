"""A step span carries the release, its counts, outcome, and usage, and its duration (LOG-21).

Spans go through the redaction of the telemetry setup to an in-memory exporter, so each test
sees what would leave the process.
"""

import dataclasses

import pytest
from opentelemetry import trace
from opentelemetry.sdk._logs.export import InMemoryLogRecordExporter
from opentelemetry.sdk.metrics.export import HistogramDataPoint
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import StatusCode

from app.drafting import JudgeStatus
from app.platform import STEP_DURATION_METRIC, SpanCount, SpanName
from app.platform.adapters.step_tracer import OpenTelemetryStepTracer
from app.platform.adapters.telemetry import (
    ExportSchedule,
    Telemetry,
    TelemetryExporters,
    build_resource,
    create_telemetry,
)
from tests.unit.platform.fakes import RecordingMetricExporter
from tests.unit.release.fakes import EXAMPLE_VERSIONS

RELEASE_ATTRIBUTES = dataclasses.asdict(EXAMPLE_VERSIONS)
SCHEDULE = ExportSchedule(timeout_ms=10_000, metric_interval_ms=60_000)
MESSAGE_TEXT = "Where is my order [ORDER_ID_1]"
# The buckets of the same metric in backend (its metrics_export.py), in milliseconds.
BACKEND_STEP_BUCKETS_MS = (
    50,
    100,
    250,
    500,
    1000,
    2000,
    3000,
    4000,
    6000,
    8000,
    10000,
    12000,
    15000,
    20000,
)


class StepFailedError(Exception):
    """A failure inside a step, whose message holds text that must never leave."""

    def __init__(self) -> None:
        super().__init__(MESSAGE_TEXT)


def traced() -> tuple[
    Telemetry, OpenTelemetryStepTracer, InMemorySpanExporter, RecordingMetricExporter
]:
    spans, metrics = InMemorySpanExporter(), RecordingMetricExporter()
    telemetry = create_telemetry(
        build_resource("0.1.0"),
        TelemetryExporters(spans=spans, metrics=metrics, logs=InMemoryLogRecordExporter()),
        SCHEDULE,
    )
    tracer = OpenTelemetryStepTracer(
        telemetry.tracer_provider, telemetry.meter_provider, RELEASE_ATTRIBUTES
    )
    return telemetry, tracer, spans, metrics


def exported_span(telemetry: Telemetry, spans: InMemorySpanExporter) -> ReadableSpan:
    telemetry.tracer_provider.force_flush()
    (span,) = spans.get_finished_spans()
    return span


def test_a_step_span_carries_the_release_its_counts_its_outcome_and_its_usage() -> None:
    telemetry, tracer, spans, _metrics = traced()

    with tracer.step(SpanName.GENERATE_DRAFT):
        tracer.record_count(SpanCount.CITATION_COUNT, 2)
        tracer.record_outcome(JudgeStatus.PASS, ("judge_flagged", "missing_information"))
        tracer.record_llm_usage(120, 40, 9)
        trace.get_current_span().set_attribute("draft_text", "Your refund is on its way")

    span = exported_span(telemetry, spans)
    assert span.name == "generate_draft"
    assert dict(span.attributes or {}) == {
        **RELEASE_ATTRIBUTES,
        "citation_count": 2,
        "outcome_status": "PASS",
        "reason_codes": "judge_flagged,missing_information",
        "gen_ai.usage.input_tokens": 120,
        "gen_ai.usage.output_tokens": 40,
        "supportiq.llm.cost_micro_usd": 9,
    }
    assert span.status.status_code is StatusCode.UNSET


def test_a_failed_step_has_the_error_status_and_its_reason_code() -> None:
    telemetry, tracer, spans, _metrics = traced()

    with tracer.step(SpanName.CHECK_GROUNDING):
        tracer.record_failure("grounding_failed")

    span = exported_span(telemetry, spans)
    assert span.status.status_code is StatusCode.ERROR
    attributes = span.attributes or {}
    assert (attributes["outcome_status"], attributes["reason_codes"]) == (
        "failed",
        "grounding_failed",
    )


def test_an_exception_that_leaves_a_step_keeps_only_its_error_type() -> None:
    telemetry, tracer, spans, _metrics = traced()

    with pytest.raises(StepFailedError), tracer.step(SpanName.JUDGE_DRAFT):
        raise StepFailedError

    span = exported_span(telemetry, spans)
    assert (span.status.status_code, span.status.description) == (StatusCode.ERROR, None)
    (event,) = span.events
    error_type = f"{StepFailedError.__module__}.{StepFailedError.__qualname__}"
    assert dict(event.attributes or {}) == {"exception.type": error_type}
    assert MESSAGE_TEXT not in span.to_json()


def test_each_step_records_its_duration_with_the_step_name_only() -> None:
    telemetry, tracer, _spans, metrics = traced()

    with tracer.step(SpanName.CLASSIFY_INTENT):
        pass
    telemetry.meter_provider.force_flush()

    (collection,) = metrics.collections
    (metric,) = collection.resource_metrics[0].scope_metrics[0].metrics
    (point,) = metric.data.data_points
    assert (metric.name, metric.unit) == (STEP_DURATION_METRIC, "ms")
    assert dict(point.attributes or {}) == {"step": "classify_intent"}
    assert isinstance(point, HistogramDataPoint)
    assert tuple(point.explicit_bounds) == BACKEND_STEP_BUCKETS_MS
