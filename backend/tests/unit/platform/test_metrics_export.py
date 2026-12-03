"""Tests of the metrics adapter: names, units, types, attributes, and Views (LOG-24, LOG-25).

Readings go to an in-memory reader through the same meter provider and Views as in
production, so what these tests read is what an exporter would send (telemetry export
design, Testing and evaluation).
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from http import HTTPStatus

import httpx
import pytest
from fastapi import FastAPI, Response
from opentelemetry.sdk.metrics.export import (
    Histogram,
    HistogramDataPoint,
    InMemoryMetricReader,
    Metric,
    NumberDataPoint,
    Sum,
)
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from app.platform import MaskType, PipelineStep, PseudonymizationOutcome, TokenDirection
from app.platform.adapters.metrics_export import (
    HTTP_SERVER_DURATION,
    METRIC_SPECS,
    OpenTelemetryMetricRecorder,
    create_meter_provider,
)
from app.platform.adapters.telemetry import (
    RedactingSpanProcessor,
    instrument_application,
    telemetry_resource,
)

SUGGESTION_TARGETS_S = (4.0, 12.0)
ORDER_PATH = "/v1/shop/orders/ORD-20931"
CAPTURED_HEADER = "x-order-id"
CAPTURE_REQUEST_HEADERS_VARIABLE = "OTEL_INSTRUMENTATION_HTTP_CAPTURE_HEADERS_SERVER_REQUEST"
# The attributes in which the instrumentation puts a captured header.
CAPTURED_ATTRIBUTES = ("http.request.header.", "http.response.header.")


class Trigger(StrEnum):
    TICKET_CREATED = "ticket_created"


class Status(StrEnum):
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class Code(StrEnum):
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"


class Decision(StrEnum):
    APPROVE = "approve"
    ESCALATE = "escalate"


class Intent(StrEnum):
    TRACK_ORDER = "track_order"


class Mode(StrEnum):
    ASSISTED = "assisted"


type Reading = Callable[[OpenTelemetryMetricRecorder], None]


class ExcludeEveryUrl:
    """What `OTEL_PYTHON_FASTAPI_EXCLUDED_URLS=.*` would leave in the instrumentation."""

    def url_disabled(self, url: str) -> bool:
        del url
        return True


def recorder_and_reader() -> tuple[OpenTelemetryMetricRecorder, InMemoryMetricReader]:
    reader = InMemoryMetricReader()
    provider = create_meter_provider(reader, telemetry_resource("build-test"))
    return OpenTelemetryMetricRecorder(provider), reader


def collect(reader: InMemoryMetricReader) -> dict[str, Metric]:
    data = reader.get_metrics_data()
    if data is None:
        return {}
    return {
        metric.name: metric
        for resource_metrics in data.resource_metrics
        for scope_metrics in resource_metrics.scope_metrics
        for metric in scope_metrics.metrics
    }


def only_point(metric: Metric) -> NumberDataPoint | HistogramDataPoint:
    (point,) = metric.data.data_points
    assert isinstance(point, NumberDataPoint | HistogramDataPoint)
    return point


@dataclass(frozen=True, slots=True)
class MetricCase:
    """One call of the recorder and the data point it must produce."""

    reading: Reading
    name: str
    unit: str
    attributes: Mapping[str, str]
    value: float


METRIC_CASES = (
    MetricCase(
        lambda m: m.record_suggestion_duration(Trigger.TICKET_CREATED, Status.COMPLETED, 3_500),
        "supportiq.suggestion.duration",
        "s",
        {"trigger": "ticket_created", "draft_status": "completed"},
        3.5,
    ),
    MetricCase(
        lambda m: m.record_pipeline_step_duration(PipelineStep.LLM, 1_200),
        "supportiq.pipeline.step.duration",
        "ms",
        {"step": "llm"},
        1_200,
    ),
    MetricCase(
        lambda m: m.record_suggestion_outcome(Status.CANCELLED),
        "supportiq.suggestion.outcomes",
        "{suggestion}",
        {"draft_status": "cancelled"},
        1,
    ),
    MetricCase(
        lambda m: m.record_suggestion_reason_code(Code.INSUFFICIENT_EVIDENCE),
        "supportiq.suggestion.reason_codes",
        "{reason_code}",
        {"reason_code": "insufficient_evidence"},
        1,
    ),
    MetricCase(
        lambda m: m.record_llm_tokens(TokenDirection.OUTPUT, 321),
        "supportiq.llm.tokens",
        "{token}",
        {"direction": "output"},
        321,
    ),
    MetricCase(lambda m: m.record_llm_cost(1_500), "supportiq.llm.cost", "{micro-USD}", {}, 1_500),
    MetricCase(
        lambda m: m.record_ai_service_unavailable(),
        "supportiq.ai_service.unavailable",
        "{event}",
        {},
        1,
    ),
    MetricCase(
        lambda m: m.record_staff_decision(Decision.APPROVE, Intent.TRACK_ORDER),
        "supportiq.staff.decisions",
        "{decision}",
        {"decision": "approve", "intent": "track_order"},
        1,
    ),
    MetricCase(
        lambda m: m.record_staff_decision(Decision.ESCALATE, None),
        "supportiq.staff.decisions",
        "{decision}",
        {"decision": "escalate"},
        1,
    ),
    MetricCase(
        lambda m: m.record_staff_reason_code(Decision.APPROVE, Code.INSUFFICIENT_EVIDENCE),
        "supportiq.staff.reason_codes",
        "{reason_code}",
        {"decision": "approve", "reason_code": "insufficient_evidence"},
        1,
    ),
    MetricCase(
        lambda m: m.record_ticket_handling_duration(Mode.ASSISTED, 95_000),
        "supportiq.ticket.handling.duration",
        "s",
        {"mode": "assisted"},
        95.0,
    ),
    MetricCase(
        lambda m: m.record_pseudonymization_outcome(PseudonymizationOutcome.FAILED),
        "supportiq.pseudonymization.outcomes",
        "{message}",
        {"outcome": "failed"},
        1,
    ),
    MetricCase(
        lambda m: m.record_masks_applied(MaskType.EMAIL, 0),
        "supportiq.masking.applied",
        "{mask}",
        {"type": "email"},
        0,
    ),
    MetricCase(
        lambda m: m.record_lease_expiration(),
        "supportiq.suggestion_job.lease_expirations",
        "{job}",
        {},
        1,
    ),
)


@pytest.mark.parametrize("case", METRIC_CASES, ids=lambda case: case.name)
def test_each_method_records_its_metric_with_its_unit_and_attributes(case: MetricCase) -> None:
    recorder, reader = recorder_and_reader()

    case.reading(recorder)

    metric = collect(reader)[case.name]
    point = only_point(metric)
    assert metric.unit == case.unit
    assert dict(point.attributes or {}) == case.attributes
    if isinstance(metric.data, Histogram):
        assert isinstance(point, HistogramDataPoint)
        assert (point.count, point.sum) == (1, case.value)
    else:
        assert isinstance(metric.data, Sum)
        assert metric.data.is_monotonic
        assert isinstance(point, NumberDataPoint)
        assert point.value == case.value


def test_every_metric_of_the_table_except_the_http_duration_has_a_method() -> None:
    recorder, reader = recorder_and_reader()
    exercise_every_method(recorder)

    names = set(collect(reader))

    assert names == {spec.name for spec in METRIC_SPECS} - {HTTP_SERVER_DURATION}


def exercise_every_method(recorder: OpenTelemetryMetricRecorder) -> None:
    recorder.record_suggestion_duration(Trigger.TICKET_CREATED, Status.COMPLETED, 1_000)
    recorder.record_pipeline_step_duration(PipelineStep.TOTAL, 10)
    recorder.record_suggestion_outcome(Status.COMPLETED)
    recorder.record_suggestion_reason_code(Code.INSUFFICIENT_EVIDENCE)
    recorder.record_llm_tokens(TokenDirection.INPUT, 1)
    recorder.record_llm_cost(1)
    recorder.record_ai_service_unavailable()
    recorder.record_staff_decision(Decision.APPROVE, Intent.TRACK_ORDER)
    recorder.record_staff_reason_code(Decision.APPROVE, Code.INSUFFICIENT_EVIDENCE)
    recorder.record_ticket_handling_duration(Mode.ASSISTED, 1_000)
    recorder.record_pseudonymization_outcome(PseudonymizationOutcome.SUCCEEDED)
    recorder.record_masks_applied(MaskType.CARD, 1)
    recorder.record_lease_expiration()


def test_the_view_drops_an_attribute_outside_the_table() -> None:
    reader = InMemoryMetricReader()
    provider = create_meter_provider(reader, telemetry_resource("build-test"))
    counter = provider.get_meter("test").create_counter("supportiq.suggestion.outcomes")

    counter.add(1, {"draft_status": "completed", "ticket_id": "T-1", "server.address": "x"})

    point = only_point(collect(reader)["supportiq.suggestion.outcomes"])
    assert dict(point.attributes or {}) == {"draft_status": "completed"}


def test_an_instrument_outside_the_table_is_dropped() -> None:
    reader = InMemoryMetricReader()
    provider = create_meter_provider(reader, telemetry_resource("build-test"))
    meter = provider.get_meter("test")

    meter.create_up_down_counter("http.server.active_requests").add(1, {"url.path": ORDER_PATH})
    meter.create_counter("supportiq.unknown").add(1)

    assert collect(reader) == {}


def test_the_suggestion_duration_buckets_have_the_targets_of_nfr_08_as_bounds() -> None:
    recorder, reader = recorder_and_reader()

    recorder.record_suggestion_duration(Trigger.TICKET_CREATED, Status.COMPLETED, 4_000)

    point = only_point(collect(reader)["supportiq.suggestion.duration"])
    assert isinstance(point, HistogramDataPoint)
    assert set(SUGGESTION_TARGETS_S) <= set(point.explicit_bounds)


def test_no_reading_carries_an_exemplar_even_inside_a_span() -> None:
    recorder, reader = recorder_and_reader()

    with TracerProvider().get_tracer("test").start_as_current_span("request"):
        recorder.record_suggestion_duration(Trigger.TICKET_CREATED, Status.COMPLETED, 2_000)
        recorder.record_suggestion_outcome(Status.COMPLETED)

    for metric in collect(reader).values():
        assert only_point(metric).exemplars == []


def test_the_resource_of_every_metric_has_only_the_fixed_values(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OTEL_RESOURCE_ATTRIBUTES", "deployment.environment=leak,ticket_id=T-1")
    monkeypatch.setenv("OTEL_SERVICE_NAME", "not-backend")
    recorder, reader = recorder_and_reader()

    recorder.record_lease_expiration()

    data = reader.get_metrics_data()
    assert data is not None
    (resource_metrics,) = data.resource_metrics
    assert dict(resource_metrics.resource.attributes) == {
        "service.name": "backend",
        "service.version": "build-test",
    }


async def request_an_order(reader: InMemoryMetricReader, spans: InMemorySpanExporter) -> None:
    """Send one request to an instrumented application, with a header."""
    app = FastAPI()

    @app.get("/v1/shop/orders/{order_id}")
    async def handle_get_order(order_id: str) -> Response:
        del order_id
        return Response(status_code=HTTPStatus.NO_CONTENT)

    tracer_provider = TracerProvider()
    tracer_provider.add_span_processor(RedactingSpanProcessor(SimpleSpanProcessor(spans)))
    instrument_application(
        app, tracer_provider, create_meter_provider(reader, telemetry_resource("build-test"))
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://backend.test") as client:
        await client.get(f"{ORDER_PATH}?cursor=abc", headers={CAPTURED_HEADER: ORDER_PATH})


@pytest.mark.anyio
async def test_the_http_duration_has_the_stable_name_and_unit_and_only_three_attributes() -> None:
    reader = InMemoryMetricReader()

    await request_an_order(reader, InMemorySpanExporter())

    metrics = collect(reader)
    metric = metrics[HTTP_SERVER_DURATION]
    point = only_point(metric)
    assert set(metrics) == {HTTP_SERVER_DURATION}
    assert metric.unit == "s"
    assert dict(point.attributes or {}) == {
        "http.request.method": "GET",
        "http.route": "/v1/shop/orders/{order_id}",
        "http.response.status_code": HTTPStatus.NO_CONTENT,
    }


@pytest.mark.anyio
async def test_no_otel_variable_drops_a_route_or_lets_a_captured_header_leave(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The instrumentation reads its excluded URLs from the environment when it is imported, so
    # the value that such a variable would have left is set where it is kept.
    monkeypatch.setattr(
        "opentelemetry.instrumentation.fastapi._excluded_urls_from_env", ExcludeEveryUrl()
    )
    monkeypatch.setenv(CAPTURE_REQUEST_HEADERS_VARIABLE, CAPTURED_HEADER)
    reader = InMemoryMetricReader()
    spans = InMemorySpanExporter()

    await request_an_order(reader, spans)

    (server_span,) = (span for span in spans.get_finished_spans() if span.name.startswith("GET"))
    assert HTTP_SERVER_DURATION in collect(reader)
    assert not [
        name for name in (server_span.attributes or {}) if name.startswith(CAPTURED_ATTRIBUTES)
    ]
