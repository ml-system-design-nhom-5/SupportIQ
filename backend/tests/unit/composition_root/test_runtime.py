"""Tests of the values that the composition root takes from the settings.

The database TLS (SEC-28), and the destination, the authorization header, and the timeouts of
the exports of spans, metrics, and log records (ADR-0016, telemetry export design).
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from opentelemetry.sdk._logs.export import InMemoryLogRecordExporter
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from app.composition_root.runtime import database_ca_file
from app.composition_root.telemetry_wiring import build_telemetry
from app.platform.settings import DatabaseTls, TelemetryExporter
from tests.unit.platform.settings_builders import TEST_OTLP_AUTHORIZATION, build_test_settings

CA_FILE = Path("certs/another-root-ca.crt")
OTLP_ENDPOINT = "https://otlp.test/otlp"
LOCAL_ENDPOINT = "http://otel-lgtm:4318"
EXPORT_TIMEOUT_MS = 4_000
EXPORT_INTERVAL_MS = 30_000
# In-memory stand-ins, so no test opens a connection. The fake metric reader ignores its
# exporter.
FAKE_EXPORTERS: dict[str, Callable[[], object]] = {
    "create_otlp_span_exporter": InMemorySpanExporter,
    "create_otlp_metric_exporter": object,
    "create_otlp_log_exporter": InMemoryLogRecordExporter,
}
EXPORTER_FACTORIES = tuple(FAKE_EXPORTERS)


@dataclass(frozen=True, slots=True)
class ExporterCall:
    factory: str
    endpoint: str
    timeout_ms: int
    authorization: str | None


@dataclass(slots=True)
class ExporterCalls:
    calls: list[ExporterCall] = field(default_factory=list[ExporterCall])
    reader_intervals: list[tuple[int, int]] = field(default_factory=list[tuple[int, int]])


@pytest.fixture
def exporter_calls(monkeypatch: pytest.MonkeyPatch) -> ExporterCalls:
    """Replace the three exporters and the metric reader with recorders that open nothing."""
    recorded = ExporterCalls()
    for factory in EXPORTER_FACTORIES:
        monkeypatch.setattr(
            f"app.composition_root.telemetry_wiring.{factory}", _recorder(factory, recorded)
        )

    def record_reader(
        _exporter: object, *, export_interval_ms: int, export_timeout_ms: int
    ) -> InMemoryMetricReader:
        recorded.reader_intervals.append((export_interval_ms, export_timeout_ms))
        return InMemoryMetricReader()

    monkeypatch.setattr("app.composition_root.telemetry_wiring.create_metric_reader", record_reader)
    return recorded


def _recorder(factory: str, recorded: ExporterCalls) -> Callable[..., object]:
    def record(endpoint: str, *, timeout_ms: int, authorization: str | None) -> object:
        recorded.calls.append(ExporterCall(factory, endpoint, timeout_ms, authorization))
        return FAKE_EXPORTERS[factory]()

    return record


def test_verify_full_checks_the_ca_file_of_the_settings() -> None:
    settings = build_test_settings(database_tls=DatabaseTls.VERIFY_FULL, database_ca_file=CA_FILE)

    assert database_ca_file(settings) == CA_FILE


def test_disable_gives_no_ca_file_so_no_tls() -> None:
    settings = build_test_settings(database_tls=DatabaseTls.DISABLE, database_ca_file=CA_FILE)

    assert database_ca_file(settings) is None


def test_the_initial_settings_check_the_committed_ca_file() -> None:
    assert database_ca_file(build_test_settings()) == Path("certs/supabase-root-ca.crt")


@pytest.mark.parametrize("header", [TEST_OTLP_AUTHORIZATION, None])
def test_the_three_exporters_get_the_endpoint_timeout_and_secret_header_of_the_settings(
    exporter_calls: ExporterCalls, header: str | None
) -> None:
    settings = build_test_settings(
        telemetry_exporter=TelemetryExporter.OTLP,
        otlp_endpoint=OTLP_ENDPOINT,
        otlp_authorization_header=header,
        otlp_export_timeout_ms=EXPORT_TIMEOUT_MS,
    )

    build_telemetry(settings)

    assert sorted(exporter_calls.calls, key=lambda call: call.factory) == [
        ExporterCall(factory, OTLP_ENDPOINT, EXPORT_TIMEOUT_MS, header)
        for factory in sorted(EXPORTER_FACTORIES)
    ]


def test_the_local_exporter_sends_to_the_local_endpoint_without_a_header(
    exporter_calls: ExporterCalls,
) -> None:
    settings = build_test_settings(
        telemetry_exporter=TelemetryExporter.OTLP_LOCAL, otlp_endpoint=LOCAL_ENDPOINT
    )

    telemetry = build_telemetry(settings)

    # The URL setting adds a final slash to a URL without a path; each exporter drops it.
    assert {call.endpoint.rstrip("/") for call in exporter_calls.calls} == {LOCAL_ENDPOINT}
    assert {call.authorization for call in exporter_calls.calls} == {None}
    assert telemetry.logger_provider is not None


def test_the_metric_reader_gets_the_interval_and_timeout_of_the_settings(
    exporter_calls: ExporterCalls,
) -> None:
    settings = build_test_settings(
        telemetry_exporter=TelemetryExporter.OTLP,
        otlp_endpoint=OTLP_ENDPOINT,
        otlp_export_timeout_ms=EXPORT_TIMEOUT_MS,
        otlp_metric_export_interval_ms=EXPORT_INTERVAL_MS,
    )

    build_telemetry(settings)

    assert exporter_calls.reader_intervals == [(EXPORT_INTERVAL_MS, EXPORT_TIMEOUT_MS)]


def test_nothing_is_exported_and_no_logger_provider_exists_with_none(
    exporter_calls: ExporterCalls,
) -> None:
    settings = build_test_settings(
        telemetry_exporter=TelemetryExporter.NONE, otlp_endpoint=OTLP_ENDPOINT
    )

    telemetry = build_telemetry(settings)

    assert exporter_calls.calls == []
    assert exporter_calls.reader_intervals == []
    assert telemetry.logger_provider is None
    assert telemetry.shutdowns() == (
        telemetry.tracer_provider.shutdown,
        telemetry.meter_provider.shutdown,
    )


def test_the_shutdowns_share_the_export_timeout_and_run_tracer_meter_logger(
    exporter_calls: ExporterCalls,
) -> None:
    settings = build_test_settings(
        telemetry_exporter=TelemetryExporter.OTLP,
        otlp_endpoint=OTLP_ENDPOINT,
        otlp_export_timeout_ms=EXPORT_TIMEOUT_MS,
    )

    telemetry = build_telemetry(settings)

    assert telemetry.shutdown_deadline_ms == EXPORT_TIMEOUT_MS
    assert telemetry.logger_provider is not None
    assert telemetry.shutdowns() == (
        telemetry.tracer_provider.shutdown,
        telemetry.meter_provider.shutdown,
        telemetry.logger_provider.shutdown,
    )
    assert len(exporter_calls.calls) == len(EXPORTER_FACTORIES)
