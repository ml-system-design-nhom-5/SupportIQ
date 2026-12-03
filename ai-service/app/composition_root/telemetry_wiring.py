"""The telemetry of a replica, wired from the settings and the egress allow-list (ADR-0039).

The destination is checked at startup, before the release, so a wrong endpoint stops the
replica with `settings.invalid` instead of dropping every export (ADR-0039, decision driver 3).
The telemetry client comes from the egress module only: with `otlp`, from `create_egress_client`
bound to the telemetry list; with `otlp_local`, the client that reaches only the local Grafana
stack (ADR-0039, Destination and egress, statement 3). With `none`, no client exists.
"""

import functools
from collections.abc import Mapping
from dataclasses import dataclass
from importlib import metadata
from typing import assert_never

import httpx

from app.platform import StepTracer
from app.platform.adapters.egress import (
    EgressAllowList,
    TelemetryEndpointRefusedError,
    check_local_telemetry_endpoint,
    check_telemetry_endpoint,
    create_egress_client,
    create_local_telemetry_client,
)
from app.platform.adapters.logging_setup import attach_log_export, detach_log_export
from app.platform.adapters.otlp_export import (
    LOGS_PATH,
    OtlpDestination,
    OtlpMetricExporter,
    OtlpSender,
    OtlpSpanExporter,
)
from app.platform.adapters.step_tracer import OpenTelemetryStepTracer
from app.platform.adapters.telemetry import (
    ExportSchedule,
    LogRecordExport,
    OtlpLogExporter,
    Telemetry,
    TelemetryExporters,
    build_resource,
    create_telemetry,
    shut_down_telemetry,
)
from app.platform.settings import Settings, TelemetryExporter

# The setting that `settings.invalid` names when the egress module refuses the endpoint.
OTLP_ENDPOINT_SETTING = "otlp_endpoint"
# The distribution whose version is the `service.version` of the resource.
_DISTRIBUTION_NAME = "supportiq-ai-service"
# Without an exporter, nothing runs on a schedule and nothing is flushed, so any value fits.
_NO_EXPORT_TIMEOUT_MS = 1


@dataclass(frozen=True, slots=True)
class ReplicaTelemetry:
    """The telemetry of one replica: its providers, and the client that the lifespan closes.

    Attributes:
        telemetry: The tracer and meter providers.
        client: The telemetry client of the egress module, or None with `none`.
        shutdown_timeout_ms: The one deadline of the flushes at shutdown.
    """

    telemetry: Telemetry
    client: httpx.Client | None
    shutdown_timeout_ms: int

    def shut_down(self) -> None:
        """Stop the log export, flush the providers in the deadline, and close the client."""
        if self.telemetry.is_exported:
            detach_log_export()
        shut_down_telemetry(self.telemetry, self.shutdown_timeout_ms)
        if self.client is not None:
            self.client.close()

    def step_tracer(self, release_attributes: Mapping[str, str]) -> StepTracer:
        """Create the tracer of the pipeline steps, on the providers of the replica.

        Args:
            release_attributes: The release ID and the version of each asset that the replica
                serves, which every step span carries (LOG-21).

        Returns:
            The tracer.
        """
        return OpenTelemetryStepTracer(
            self.telemetry.tracer_provider, self.telemetry.meter_provider, release_attributes
        )


def check_telemetry_destination(settings: Settings, allow_list: EgressAllowList) -> None:
    """Check that the OTLP endpoint is a destination of `TELEMETRY_EXPORTER`.

    Args:
        settings: The validated settings.
        allow_list: The checked egress allow-list.

    Raises:
        TelemetryEndpointRefusedError: With `otlp`, the endpoint is not HTTPS on the default
            port to the host of the telemetry list; with `otlp_local`, it is not plain HTTP to
            `otel-lgtm` or a loopback address (ADR-0039, Destination and egress, statement 5).
    """
    exporter = settings.telemetry_exporter
    match exporter:
        case TelemetryExporter.NONE:
            return
        case TelemetryExporter.OTLP:
            check_telemetry_endpoint(_endpoint(settings), allow_list)
        case TelemetryExporter.OTLP_LOCAL:
            check_local_telemetry_endpoint(_endpoint(settings))
        case _:
            assert_never(exporter)


def build_replica_telemetry(settings: Settings, allow_list: EgressAllowList) -> ReplicaTelemetry:
    """Create the providers of a replica and, unless the exporter is `none`, its client.

    Creating them does no I/O; the background exports start with the first span or reading.

    Args:
        settings: The validated settings, whose destination `check_telemetry_destination`
            accepted.
        allow_list: The checked egress allow-list.

    Returns:
        The telemetry of the replica.

    Raises:
        TelemetryEndpointRefusedError: The endpoint is not a destination of its exporter.
    """
    timeout_ms = settings.otlp_export_timeout_ms
    schedule = ExportSchedule(timeout_ms, settings.otlp_metric_export_interval_ms)
    resource = build_resource(metadata.version(_DISTRIBUTION_NAME))
    client = _telemetry_client(settings, allow_list)
    if client is None:
        return ReplicaTelemetry(create_telemetry(resource, None, schedule), None, timeout_ms)
    header = settings.otlp_authorization_header
    sender = OtlpSender(
        client,
        OtlpDestination(
            endpoint=_endpoint(settings),
            timeout_ms=timeout_ms,
            authorization=None if header is None else header.get_secret_value(),
        ),
    )
    exporters = TelemetryExporters(
        spans=OtlpSpanExporter(sender),
        metrics=OtlpMetricExporter(sender),
        logs=OtlpLogExporter(functools.partial(sender.send, LOGS_PATH)),
    )
    return ReplicaTelemetry(create_telemetry(resource, exporters, schedule), client, timeout_ms)


def export_log_lines(telemetry: ReplicaTelemetry) -> None:
    """Export every log line from `info` up with its stdout fields, unless nothing is exported.

    Args:
        telemetry: The telemetry of the replica, after `configure_logging` has run.
    """
    if telemetry.telemetry.is_exported:
        attach_log_export(LogRecordExport(telemetry.telemetry.logger_provider))


def telemetry_without_export() -> ReplicaTelemetry:
    """Create telemetry whose spans and metrics stay in the process.

    An application that a test or the gate's route check builds gets it.

    Returns:
        The providers without an exporter and without a client; nothing is flushed.
    """
    resource = build_resource(metadata.version(_DISTRIBUTION_NAME))
    schedule = ExportSchedule(_NO_EXPORT_TIMEOUT_MS, _NO_EXPORT_TIMEOUT_MS)
    return ReplicaTelemetry(create_telemetry(resource, None, schedule), None, _NO_EXPORT_TIMEOUT_MS)


def _telemetry_client(settings: Settings, allow_list: EgressAllowList) -> httpx.Client | None:
    exporter = settings.telemetry_exporter
    match exporter:
        case TelemetryExporter.NONE:
            return None
        case TelemetryExporter.OTLP:
            check_telemetry_endpoint(_endpoint(settings), allow_list)
            return create_egress_client(allow_list.telemetry_hosts)
        case TelemetryExporter.OTLP_LOCAL:
            return create_local_telemetry_client(_endpoint(settings))
        case _:
            assert_never(exporter)


def _endpoint(settings: Settings) -> str:
    # The settings require an endpoint unless the exporter is `none`.
    if settings.otlp_endpoint is None:
        raise TelemetryEndpointRefusedError
    return settings.otlp_endpoint
