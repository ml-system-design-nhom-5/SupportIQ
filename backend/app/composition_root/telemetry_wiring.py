"""The telemetry providers of a `backend` replica, chosen by the settings (telemetry design).

`TELEMETRY_EXPORTER` chooses whether spans, metrics, and log records leave the process. All
three go to the base URL `OTLP_ENDPOINT`, with the same `Authorization` header and timeout.
With `none`, the providers keep everything in the process: spans still give every request a
trace ID, and the meter provider has no reader. The settings already refuse a plain HTTP
destination for `otlp` and any destination other than `otel-lgtm` or a loopback address for
`otlp_local` (SEC-28).
"""

from collections.abc import Callable
from dataclasses import dataclass

from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.trace import TracerProvider

from app.platform.adapters.log_export import (
    ExportingLoggerProvider,
    create_logger_provider,
    create_otlp_log_exporter,
)
from app.platform.adapters.metrics_export import (
    create_meter_provider,
    create_metric_reader,
    create_otlp_metric_exporter,
)
from app.platform.adapters.telemetry import (
    create_otlp_span_exporter,
    create_tracer_provider,
    telemetry_resource,
)
from app.platform.settings import Settings, TelemetryExporter


@dataclass(frozen=True, slots=True)
class Telemetry:
    """The telemetry providers of the process, never installed as globals.

    Attributes:
        tracer_provider: Creates every span.
        meter_provider: Creates every metric instrument; without a reader when nothing is
            exported.
        logger_provider: Exports the log records, or None when nothing is exported.
        shutdown_deadline_ms: The one deadline that the shutdowns of the three providers
            share (telemetry design, Shutdown, statement 2).
    """

    tracer_provider: TracerProvider
    meter_provider: MeterProvider
    logger_provider: ExportingLoggerProvider | None
    shutdown_deadline_ms: int

    def shutdowns(self) -> tuple[Callable[[], object], ...]:
        """Return the shutdowns of the providers, in order: tracer, meter, logger.

        Returns:
            The shutdowns. Each one exports what its provider still holds.
        """
        shutdowns: tuple[Callable[[], object], ...] = (
            self.tracer_provider.shutdown,
            self.meter_provider.shutdown,
        )
        if self.logger_provider is None:
            return shutdowns
        return (*shutdowns, self.logger_provider.shutdown)


def build_telemetry(settings: Settings) -> Telemetry:
    """Create the providers with the exporters that the settings choose.

    Returns:
        The providers. Their exports carry `otlp_authorization_header`, when it is set, as
        their `Authorization` header (ADR-0016).
    """
    resource = telemetry_resource(settings.backend_build_version)
    deadline_ms = settings.otlp_export_timeout_ms
    endpoint = settings.otlp_endpoint
    if settings.telemetry_exporter is TelemetryExporter.NONE or endpoint is None:
        return Telemetry(
            tracer_provider=create_tracer_provider(None, resource),
            meter_provider=create_meter_provider(None, resource),
            logger_provider=None,
            shutdown_deadline_ms=deadline_ms,
        )
    header = settings.otlp_authorization_header
    authorization = None if header is None else header.get_secret_value()
    timeout_ms = settings.otlp_export_timeout_ms
    metric_reader = create_metric_reader(
        create_otlp_metric_exporter(
            str(endpoint), timeout_ms=timeout_ms, authorization=authorization
        ),
        export_interval_ms=settings.otlp_metric_export_interval_ms,
        export_timeout_ms=timeout_ms,
    )
    return Telemetry(
        tracer_provider=create_tracer_provider(
            create_otlp_span_exporter(
                str(endpoint), timeout_ms=timeout_ms, authorization=authorization
            ),
            resource,
        ),
        meter_provider=create_meter_provider(metric_reader, resource),
        logger_provider=create_logger_provider(
            create_otlp_log_exporter(
                str(endpoint), timeout_ms=timeout_ms, authorization=authorization
            ),
            resource,
        ),
        shutdown_deadline_ms=deadline_ms,
    )
