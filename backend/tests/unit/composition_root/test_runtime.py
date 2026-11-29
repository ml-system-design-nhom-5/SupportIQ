"""Tests of the values that the composition root takes from the settings.

The database TLS (SEC-28) and the authorization header of the span exports (ADR-0016).
"""

from pathlib import Path

import pytest
from opentelemetry.sdk.trace.export import SpanExporter
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from app.composition_root.runtime import build_tracer_provider, database_ca_file
from app.platform.settings import DatabaseTls, TraceExporter
from tests.unit.platform.settings_builders import TEST_OTLP_AUTHORIZATION, build_test_settings

CA_FILE = Path("certs/another-root-ca.crt")
TRACES_ENDPOINT = "https://otlp.test/otlp/v1/traces"


def test_verify_full_checks_the_ca_file_of_the_settings() -> None:
    settings = build_test_settings(database_tls=DatabaseTls.VERIFY_FULL, database_ca_file=CA_FILE)

    assert database_ca_file(settings) == CA_FILE


def test_disable_gives_no_ca_file_so_no_tls() -> None:
    settings = build_test_settings(database_tls=DatabaseTls.DISABLE, database_ca_file=CA_FILE)

    assert database_ca_file(settings) is None


def test_the_initial_settings_check_the_committed_ca_file() -> None:
    assert database_ca_file(build_test_settings()) == Path("certs/supabase-root-ca.crt")


@pytest.mark.parametrize("header", [TEST_OTLP_AUTHORIZATION, None])
def test_the_span_exporter_gets_the_secret_value_of_the_authorization_setting(
    monkeypatch: pytest.MonkeyPatch, header: str | None
) -> None:
    authorizations: list[str | None] = []

    def record_exporter(
        endpoint: str, *, timeout_ms: int, authorization: str | None
    ) -> SpanExporter:
        del endpoint, timeout_ms
        authorizations.append(authorization)
        return InMemorySpanExporter()

    monkeypatch.setattr("app.composition_root.runtime.create_otlp_span_exporter", record_exporter)
    settings = build_test_settings(
        trace_exporter=TraceExporter.OTLP,
        otlp_traces_endpoint=TRACES_ENDPOINT,
        otlp_authorization_header=header,
    )

    build_tracer_provider(settings).shutdown()

    assert authorizations == [header]
