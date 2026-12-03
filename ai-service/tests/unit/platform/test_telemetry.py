"""The telemetry setup: fixed resource, redacted spans, two metrics, and a bounded shutdown.

Spans and readings go to in-memory exporters, and requests reach the application in process,
so nothing connects (TEST-16).
"""

import threading
from collections.abc import Sequence
from typing import override

import httpx
import pytest
from fastapi import FastAPI
from opentelemetry.sdk._logs.export import InMemoryLogRecordExporter
from opentelemetry.sdk.metrics.export import HistogramDataPoint
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import Status, StatusCode

from app.platform.adapters.telemetry import (
    ALLOWED_SPAN_ATTRIBUTES,
    HTTP_METRIC_ATTRIBUTES,
    HTTP_REQUEST_DURATION_METRIC,
    STEP_DURATION_METRIC,
    ExportSchedule,
    Telemetry,
    TelemetryExporters,
    build_resource,
    create_telemetry,
    instrument_application,
    redact_span,
    shut_down_telemetry,
)
from tests.unit.platform.fakes import RecordingMetricExporter

SERVICE_VERSION = "0.1.0"
SCHEDULE = ExportSchedule(timeout_ms=10_000, metric_interval_ms=60_000)
CALLER_TRACE_ID = "4bf92f3577b34da6a3ce929d0e0e4736"
TRACEPARENT = f"00-{CALLER_TRACE_ID}-00f067aa0ba902b7-01"
ORDER_ID = "ORD-77123"
SERVICE_TOKEN = "service-token-for-telemetry-tests"
STEP_NAME = "classify_intent"


class BlockingSpanExporter(SpanExporter):
    """Hold every export until the test releases it, as a destination that never answers."""

    def __init__(self) -> None:
        self.released = threading.Event()

    @override
    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        self.released.wait()
        return SpanExportResult.SUCCESS


def exported_telemetry(
    spans: SpanExporter | None = None,
) -> tuple[Telemetry, InMemorySpanExporter, RecordingMetricExporter]:
    span_exporter, metric_exporter = InMemorySpanExporter(), RecordingMetricExporter()
    exporters = TelemetryExporters(
        spans=spans or span_exporter, metrics=metric_exporter, logs=InMemoryLogRecordExporter()
    )
    telemetry = create_telemetry(build_resource(SERVICE_VERSION), exporters, SCHEDULE)
    return telemetry, span_exporter, metric_exporter


def instrumented_app(telemetry: Telemetry) -> FastAPI:
    app = FastAPI()

    @app.get("/v1/orders/{order_id}")
    async def read_order(order_id: str) -> dict[str, str]:
        return {"status": "ok", "length": str(len(order_id))}

    instrument_application(app, telemetry)
    return app


async def get_order(app: FastAPI, headers: dict[str, str]) -> httpx.Response:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://ai-service.test") as client:
        return await client.get(f"/v1/orders/{ORDER_ID}?note=secret", headers=headers)


def test_the_resource_ignores_the_otel_variables_of_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OTEL_RESOURCE_ATTRIBUTES", "ticket_id=t-1,service.name=other")
    monkeypatch.setenv("OTEL_SERVICE_NAME", "other")

    resource = build_resource(SERVICE_VERSION)

    assert dict(resource.attributes) == {"service.name": "ai-service", "service.version": "0.1.0"}


def test_a_redacted_span_keeps_only_allowed_attributes_the_error_type_and_the_status_code() -> None:
    telemetry, _spans, _metrics = exported_telemetry()
    tracer = telemetry.tracer_provider.get_tracer("test")
    with tracer.start_as_current_span("generate_draft") as span:
        span.set_attribute("http.route", "/v1/drafts")
        span.set_attribute("url.query", "message=Where is my order")
        span.record_exception(ValueError("Where is my order ORD-77123"))
        span.set_status(Status(StatusCode.ERROR, "Where is my order ORD-77123"))
    assert isinstance(span, ReadableSpan)

    redacted = redact_span(span)

    assert dict(redacted.attributes or {}) == {"http.route": "/v1/drafts"}
    (event,) = redacted.events
    assert dict(event.attributes or {}) == {"exception.type": "ValueError"}
    assert (redacted.status.status_code, redacted.status.description) == (StatusCode.ERROR, None)


@pytest.mark.anyio
async def test_a_request_span_continues_the_trace_and_keeps_no_path_query_or_header(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OTEL_INSTRUMENTATION_HTTP_CAPTURE_HEADERS_SERVER_REQUEST", "authorization")
    telemetry, spans, _metrics = exported_telemetry()
    app = instrumented_app(telemetry)

    response = await get_order(
        app, {"traceparent": TRACEPARENT, "authorization": f"Bearer {SERVICE_TOKEN}"}
    )
    telemetry.tracer_provider.force_flush()

    assert response.status_code == httpx.codes.OK
    (server_span,) = spans.get_finished_spans()
    span_context = server_span.get_span_context()
    assert span_context is not None
    assert format(span_context.trace_id, "032x") == CALLER_TRACE_ID
    assert set(server_span.attributes or {}) <= ALLOWED_SPAN_ATTRIBUTES
    assert (server_span.attributes or {})["http.route"] == "/v1/orders/{order_id}"
    exported = repr(server_span.to_json())
    assert ORDER_ID not in exported
    assert "secret" not in exported
    assert SERVICE_TOKEN not in exported


@pytest.mark.anyio
async def test_only_the_request_duration_in_seconds_leaves_with_its_three_attributes() -> None:
    telemetry, _spans, metrics = exported_telemetry()
    app = instrumented_app(telemetry)

    await get_order(app, {})
    telemetry.meter_provider.force_flush()

    assert metrics.metric_names() == {HTTP_REQUEST_DURATION_METRIC}
    (collection,) = metrics.collections
    (metric,) = collection.resource_metrics[0].scope_metrics[0].metrics
    (point,) = metric.data.data_points
    assert isinstance(point, HistogramDataPoint)
    assert metric.unit == "s"
    assert set(point.attributes or {}) == HTTP_METRIC_ATTRIBUTES
    assert (point.attributes or {})["http.route"] == "/v1/orders/{order_id}"
    assert point.exemplars == []


def test_the_step_duration_keeps_only_the_step_and_other_instruments_are_dropped() -> None:
    telemetry, _spans, metrics = exported_telemetry()
    meter = telemetry.meter_provider.get_meter("test")
    meter.create_histogram(STEP_DURATION_METRIC, unit="ms").record(
        12, {"step": STEP_NAME, "ticket_id": "ticket-1"}
    )
    meter.create_counter("supportiq.llm.tokens").add(5)

    telemetry.meter_provider.force_flush()

    assert metrics.metric_names() == {STEP_DURATION_METRIC}
    (collection,) = metrics.collections
    (metric,) = collection.resource_metrics[0].scope_metrics[0].metrics
    (point,) = metric.data.data_points
    assert dict(point.attributes or {}) == {"step": STEP_NAME}


def test_shutdown_exports_the_last_spans_and_readings_within_the_deadline() -> None:
    telemetry, spans, metrics = exported_telemetry()
    with telemetry.tracer_provider.get_tracer("test").start_as_current_span(STEP_NAME):
        pass
    meter = telemetry.meter_provider.get_meter("test")
    meter.create_histogram(STEP_DURATION_METRIC, unit="ms").record(3, {"step": STEP_NAME})

    finished = shut_down_telemetry(telemetry, SCHEDULE.timeout_ms)

    assert finished
    assert [span.name for span in spans.get_finished_spans()] == [STEP_NAME]
    assert metrics.metric_names() == {STEP_DURATION_METRIC}


def test_a_destination_that_never_answers_never_holds_the_shutdown_past_its_deadline() -> None:
    blocking = BlockingSpanExporter()
    telemetry, _spans, metrics = exported_telemetry(blocking)
    with telemetry.tracer_provider.get_tracer("test").start_as_current_span(STEP_NAME):
        pass

    finished = shut_down_telemetry(telemetry, 1)
    collections_at_deadline = list(metrics.collections)
    blocking.released.set()

    assert not finished
    assert collections_at_deadline == []


def test_without_export_shutdown_flushes_nothing() -> None:
    telemetry = create_telemetry(build_resource(SERVICE_VERSION), None, SCHEDULE)

    assert shut_down_telemetry(telemetry, SCHEDULE.timeout_ms)
    assert not telemetry.is_exported
