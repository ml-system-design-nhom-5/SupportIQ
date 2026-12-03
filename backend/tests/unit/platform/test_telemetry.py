"""Tests of the trace setup: span redaction (LOG-29, LOG-30), resource, export, and shutdown.

Only allow-listed attributes leave the process, the resource has only fixed values, the export
session takes nothing from the environment, and the shutdowns of the providers share one
deadline (telemetry export design, Shutdown).
"""

import threading
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest
import requests
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import Status, StatusCode

from app.platform import SpanName
from app.platform.adapters.telemetry import (
    TRACES_PATH,
    OpenTelemetryStepTracer,
    OpenTelemetryTraceContext,
    RedactingSpanProcessor,
    create_tracer_provider,
    export_headers,
    export_session,
    shut_down_within,
    signal_endpoint,
    telemetry_resource,
)

ORDER_PATH = "/v1/shop/orders/ORD-20931"
BUILD_VERSION = "build-test"
SHUTDOWN_DEADLINE_MS = 5_000
SHORT_DEADLINE_MS = 50
# Room for the scheduler of a busy test machine; far below a shutdown that waits forever.
SCHEDULING_MARGIN_S = 2.0
EXPORT_URL = "https://otlp.test/otlp/v1/traces"


def prepare_export(
    session: requests.Session,
) -> tuple[requests.PreparedRequest, dict[str, Any]]:
    """Prepare one export as the session would send it, without opening a connection."""
    prepared = session.prepare_request(requests.Request("POST", EXPORT_URL))
    settings = session.merge_environment_settings(EXPORT_URL, {}, None, None, None)
    return prepared, settings


def record_one_span() -> tuple[Mapping[str, object], Sequence[Mapping[str, object]]]:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(RedactingSpanProcessor(SimpleSpanProcessor(exporter)))
    with provider.get_tracer("test").start_as_current_span(
        "GET /v1/shop/orders/{order_id}"
    ) as span:
        span.set_attributes(
            {
                "http.route": "/v1/shop/orders/{order_id}",
                "http.target": ORDER_PATH,
                "url.path": ORDER_PATH,
                "url.query": "cursor=abc",
                "http.url": f"http://localhost{ORDER_PATH}",
                "client.address": "127.0.0.1",
                "http.status_code": 200,
            }
        )
        span.add_event("exception", {"exception.type": "KeyError", "exception.message": ORDER_PATH})
        span.add_event("note", {"order_id": "ORD-20931"})
    (finished,) = exporter.get_finished_spans()
    events = [dict(event.attributes or {}) for event in finished.events]
    return dict(finished.attributes or {}), events


def test_exported_span_keeps_only_allow_listed_attributes() -> None:
    attributes, _ = record_one_span()

    assert attributes == {"http.route": "/v1/shop/orders/{order_id}", "http.status_code": 200}


def test_exported_exception_event_keeps_only_the_error_type() -> None:
    _, events = record_one_span()

    assert events == [{"exception.type": "KeyError"}, {}]


def tracer_provider_with(exporter: InMemorySpanExporter) -> TracerProvider:
    provider = TracerProvider()
    provider.add_span_processor(RedactingSpanProcessor(SimpleSpanProcessor(exporter)))
    return provider


def test_recorded_failure_marks_the_span_and_keeps_only_the_error_type() -> None:
    exporter = InMemorySpanExporter()

    with tracer_provider_with(exporter).get_tracer("test").start_as_current_span("request"):
        OpenTelemetryTraceContext().record_failure(KeyError(ORDER_PATH))

    (span,) = exporter.get_finished_spans()
    (event,) = span.events
    assert span.status.status_code is StatusCode.ERROR
    assert dict(event.attributes or {}) == {"exception.type": "KeyError"}


def test_exported_status_keeps_its_code_and_loses_its_description() -> None:
    exporter = InMemorySpanExporter()

    with (
        tracer_provider_with(exporter).get_tracer("test").start_as_current_span("statement") as (
            span
        )
    ):
        span.set_status(Status(StatusCode.ERROR, f"invalid input: {ORDER_PATH}"))

    (exported,) = exporter.get_finished_spans()
    assert exported.status.status_code is StatusCode.ERROR
    assert exported.status.description is None


def test_step_runs_in_a_span_under_the_current_span() -> None:
    exporter = InMemorySpanExporter()
    provider = tracer_provider_with(exporter)

    with (
        provider.get_tracer("test").start_as_current_span("request"),
        OpenTelemetryStepTracer(provider).step(SpanName.CREATE_TICKET),
    ):
        pass

    (step, request) = exporter.get_finished_spans()
    assert step.name == "create_ticket"
    assert step.parent is not None
    assert request.context is not None
    assert step.parent.span_id == request.context.span_id


def test_step_carries_its_ticket_as_an_attribute_that_leaves_the_process() -> None:
    exporter = InMemorySpanExporter()
    tracer = OpenTelemetryStepTracer(tracer_provider_with(exporter))

    with tracer.step(SpanName.CREATE_TICKET):
        tracer.record_ticket("TCK-1001")

    (step,) = exporter.get_finished_spans()
    assert dict(step.attributes or {}) == {"ticket_id": "TCK-1001"}


def test_exception_that_leaves_a_step_marks_nothing() -> None:
    exporter = InMemorySpanExporter()
    tracer = OpenTelemetryStepTracer(tracer_provider_with(exporter))

    with pytest.raises(KeyError), tracer.step(SpanName.CREATE_TICKET):
        raise KeyError(ORDER_PATH)

    (step,) = exporter.get_finished_spans()
    assert step.status.status_code is StatusCode.UNSET
    assert step.events == ()


def test_the_resource_has_only_fixed_values_whatever_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OTEL_RESOURCE_ATTRIBUTES", "deployment.environment=leak,ticket_id=T-1")
    monkeypatch.setenv("OTEL_SERVICE_NAME", "not-backend")
    exporter = InMemorySpanExporter()

    provider = create_tracer_provider(exporter, telemetry_resource(BUILD_VERSION))
    with provider.get_tracer("test").start_as_current_span("request"):
        pass
    provider.force_flush()

    (span,) = exporter.get_finished_spans()
    assert dict(span.resource.attributes) == {
        "service.name": "backend",
        "service.version": BUILD_VERSION,
    }


def test_the_resource_names_no_version_before_the_settings_are_read() -> None:
    assert dict(telemetry_resource(None).attributes) == {"service.name": "backend"}


@pytest.mark.parametrize(
    ("base_endpoint", "signal_url"),
    [
        ("http://otel-lgtm:4318", "http://otel-lgtm:4318/v1/traces"),
        ("http://otel-lgtm:4318/", "http://otel-lgtm:4318/v1/traces"),
        ("https://otlp.test/otlp", "https://otlp.test/otlp/v1/traces"),
    ],
)
def test_each_signal_gets_its_path_under_the_base_url(base_endpoint: str, signal_url: str) -> None:
    assert signal_endpoint(base_endpoint, TRACES_PATH) == signal_url


def test_the_export_headers_carry_the_authorization_only_when_it_is_set() -> None:
    assert export_headers("Basic otlp-test-credential") == {
        "Authorization": "Basic otlp-test-credential"
    }
    assert export_headers(None) == {}


def test_the_export_session_takes_no_proxy_ca_bundle_or_netrc_from_the_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    netrc = tmp_path / "netrc"
    netrc.write_text("machine otlp.test login netrc-user password netrc-password\n")
    monkeypatch.setenv("NETRC", str(netrc))
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.test:3128")
    monkeypatch.setenv("REQUESTS_CA_BUNDLE", str(tmp_path / "ca-bundle.pem"))
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)

    # Control: a default session takes all three, so the environment of the test is effective.
    default_request, default_settings = prepare_export(requests.Session())
    assert "Authorization" in default_request.headers
    assert default_settings["proxies"] != {}
    assert default_settings["verify"] == str(tmp_path / "ca-bundle.pem")

    export_request, export_settings = prepare_export(export_session())

    assert "Authorization" not in export_request.headers
    assert export_settings["proxies"] == {}
    assert export_settings["verify"] is True


def test_the_shutdowns_run_in_order_within_the_deadline() -> None:
    order: list[str] = []

    shut_down_within(
        (
            lambda: order.append("tracer"),
            lambda: order.append("meter"),
            lambda: order.append("logger"),
        ),
        deadline_ms=SHUTDOWN_DEADLINE_MS,
    )

    assert order == ["tracer", "meter", "logger"]


def test_a_blocked_shutdown_ends_at_the_deadline_and_the_rest_is_dropped() -> None:
    release = threading.Event()
    order: list[str] = []

    def blocked_shutdown() -> None:
        order.append("tracer")
        release.wait()

    started = time.monotonic()
    shut_down_within(
        (blocked_shutdown, lambda: order.append("meter")), deadline_ms=SHORT_DEADLINE_MS
    )
    elapsed_s = time.monotonic() - started
    release.set()

    assert order == ["tracer"]
    assert elapsed_s < SHORT_DEADLINE_MS / 1_000 + SCHEDULING_MARGIN_S
