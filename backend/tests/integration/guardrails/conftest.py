"""What the guardrail tests of telemetry share: captured logs, exported spans and metrics."""

import logging
from collections.abc import Iterator

import pytest
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader, MetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SpanExporter
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from app.platform.adapters.metrics_export import create_meter_provider
from app.platform.adapters.telemetry import create_tracer_provider


@pytest.fixture
def restored_root_logger() -> Iterator[None]:
    """Give the root logger its handlers and level back after a test that configures it.

    Yields:
        Nothing.
    """
    root = logging.getLogger()
    handlers = tuple(root.handlers)
    level = root.level
    yield
    root.handlers[:] = handlers
    root.setLevel(level)


@pytest.fixture
def exported_spans(monkeypatch: pytest.MonkeyPatch) -> InMemorySpanExporter:
    """Keep every span that the application of the test exports, after its redaction.

    Args:
        monkeypatch: Replaces the tracer provider of the runtime for the test.

    Returns:
        The exporter, which holds the finished spans.
    """
    exporter = InMemorySpanExporter()

    def provider_with_exporter(
        _configured: SpanExporter | None, resource: Resource
    ) -> TracerProvider:
        return create_tracer_provider(exporter, resource)

    monkeypatch.setattr(
        "app.composition_root.telemetry_wiring.create_tracer_provider",
        provider_with_exporter,
    )
    return exporter


@pytest.fixture
def exported_metrics(monkeypatch: pytest.MonkeyPatch) -> InMemoryMetricReader:
    """Keep every reading that the application of the test records, through the Views.

    Args:
        monkeypatch: Replaces the meter provider of the runtime for the test.

    Returns:
        The reader, which collects what an exporter would send.
    """
    reader = InMemoryMetricReader()

    def provider_with_reader(_configured: MetricReader | None, resource: Resource) -> MeterProvider:
        return create_meter_provider(reader, resource)

    monkeypatch.setattr(
        "app.composition_root.telemetry_wiring.create_meter_provider", provider_with_reader
    )
    return reader
