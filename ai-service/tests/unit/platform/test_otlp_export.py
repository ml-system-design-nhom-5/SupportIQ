"""The exporters post protobuf through the telemetry client once, and drop a batch on failure.

Every client here sends through a fake network, so nothing connects (TEST-16).
"""

import functools
from http import HTTPStatus

import pytest
from opentelemetry.proto.collector.metrics.v1.metrics_service_pb2 import (
    ExportMetricsServiceRequest,
)
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
from opentelemetry.sdk._logs.export import LogRecordExportResult
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import (
    InMemoryMetricReader,
    MetricExportResult,
    MetricsData,
)
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import SpanExportResult

from app.platform.adapters.egress import create_egress_client, create_local_telemetry_client
from app.platform.adapters.otlp_export import (
    LOGS_PATH,
    METRICS_PATH,
    PROTOBUF_CONTENT_TYPE,
    TRACES_PATH,
    OtlpDestination,
    OtlpMetricExporter,
    OtlpSender,
    OtlpSpanExporter,
    TelemetryExportFailedError,
)
from app.platform.adapters.telemetry import OtlpLogExporter
from tests.unit.platform.fakes import FailingNetwork, RecordingNetwork

TELEMETRY_HOST = "otlp-gateway.example.test"
ENDPOINT = f"https://{TELEMETRY_HOST}/otlp/"
AUTHORIZATION = "Basic c3ludGhldGljOnRva2Vu"
TIMEOUT_MS = 1_500
RESOURCE = Resource({"service.name": "ai-service"})


def a_sender(network: RecordingNetwork | FailingNetwork, endpoint: str = ENDPOINT) -> OtlpSender:
    client = create_egress_client(frozenset({TELEMETRY_HOST}), network)
    return OtlpSender(client, OtlpDestination(endpoint, TIMEOUT_MS, AUTHORIZATION))


def finished_span() -> ReadableSpan:
    provider = TracerProvider(resource=RESOURCE, shutdown_on_exit=False)
    with provider.get_tracer("test").start_as_current_span("classify_intent") as span:
        span.set_attribute("candidate_count", 3)
    assert isinstance(span, ReadableSpan)
    return span


def test_a_span_batch_is_posted_once_as_protobuf_with_the_authorization_header() -> None:
    network = RecordingNetwork()

    result = OtlpSpanExporter(a_sender(network)).export([finished_span()])

    assert result is SpanExportResult.SUCCESS
    (request,) = network.requests
    assert str(request.url) == f"https://{TELEMETRY_HOST}/otlp{TRACES_PATH}"
    assert request.headers["Content-Type"] == PROTOBUF_CONTENT_TYPE
    assert request.headers["Authorization"] == AUTHORIZATION
    assert request.extensions["timeout"] == dict.fromkeys(
        ("connect", "read", "write", "pool"), TIMEOUT_MS / 1000
    )
    decoded = ExportTraceServiceRequest.FromString(request.content)
    assert decoded.resource_spans[0].scope_spans[0].spans[0].name == "classify_intent"


def readings() -> MetricsData:
    reader = InMemoryMetricReader()
    provider = MeterProvider(metric_readers=[reader], resource=RESOURCE, shutdown_on_exit=False)
    provider.get_meter("test").create_counter("supportiq.test").add(1)
    data = reader.get_metrics_data()
    assert data is not None
    return data


def test_readings_are_posted_once_to_the_metrics_path() -> None:
    network = RecordingNetwork()

    result = OtlpMetricExporter(a_sender(network)).export(readings())

    assert result is MetricExportResult.SUCCESS
    (request,) = network.requests
    assert request.url.path == f"/otlp{METRICS_PATH}"
    decoded = ExportMetricsServiceRequest.FromString(request.content)
    assert decoded.resource_metrics[0].scope_metrics[0].metrics[0].name == "supportiq.test"


def test_without_an_authorization_header_none_is_sent() -> None:
    network = RecordingNetwork()
    client = create_local_telemetry_client("http://otel-lgtm:4318", network)
    sender = OtlpSender(client, OtlpDestination("http://otel-lgtm:4318", TIMEOUT_MS))

    OtlpSpanExporter(sender).export([finished_span()])

    (request,) = network.requests
    assert "Authorization" not in request.headers
    assert str(request.url) == f"http://otel-lgtm:4318{TRACES_PATH}"


@pytest.mark.parametrize(
    "network",
    [
        RecordingNetwork(HTTPStatus.INTERNAL_SERVER_ERROR),
        RecordingNetwork(HTTPStatus.TOO_MANY_REQUESTS),
        RecordingNetwork(HTTPStatus.UNAUTHORIZED),
        FailingNetwork(),
    ],
)
def test_a_failed_export_raises_once_and_is_never_retried(
    network: RecordingNetwork | FailingNetwork,
) -> None:
    exporter = OtlpSpanExporter(a_sender(network))

    with pytest.raises(TelemetryExportFailedError) as raised:
        exporter.export([finished_span()])

    assert len(network.requests) == 1
    assert str(raised.value) == f"The export to {TRACES_PATH} failed, so its batch is dropped."


def test_an_endpoint_that_the_client_refuses_fails_the_export_before_it_connects() -> None:
    network = RecordingNetwork()
    exporter = OtlpSpanExporter(a_sender(network, "https://otlp.elsewhere.example.test/otlp"))

    with pytest.raises(TelemetryExportFailedError):
        exporter.export([finished_span()])

    assert network.requests == []


def test_after_shutdown_nothing_is_sent() -> None:
    network = RecordingNetwork()
    spans, metrics = OtlpSpanExporter(a_sender(network)), OtlpMetricExporter(a_sender(network))
    logs = OtlpLogExporter(functools.partial(a_sender(network).send, LOGS_PATH))
    spans.shutdown()
    metrics.shutdown()
    logs.shutdown()

    assert spans.export([finished_span()]) is SpanExportResult.FAILURE
    assert metrics.export(readings()) is MetricExportResult.FAILURE
    assert logs.export([]) is LogRecordExportResult.FAILURE
    assert network.requests == []
    assert (spans.force_flush(), metrics.force_flush(), logs.force_flush()) == (True,) * 3


def test_the_destination_never_shows_the_authorization_header() -> None:
    destination = OtlpDestination(ENDPOINT, TIMEOUT_MS, AUTHORIZATION)

    assert AUTHORIZATION not in repr(destination)
