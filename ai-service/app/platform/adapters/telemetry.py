"""The telemetry setup of ai-service: providers, redaction, views, instrumentation, shutdown.

This is the one telemetry setup module of ai-service (LOG-03), as `telemetry.py` is in
backend. Spans exist even when nothing is exported, so every request has a trace ID for its log
lines and Problem Details bodies (LOG-04). Before a finished span reaches its exporter, every
attribute that is not allow-listed is dropped, exception events keep only the error type, and a
status keeps only its code (ADR-0039, Content, statement 2). Views keep only the two metrics of
ai-service, each with attributes from fixed sets, and no exemplar is recorded, because an
exemplar keeps the attributes that a View drops (Content, statement 3). The resource is built
from fixed values, and every part of the SDK gets its values here, so no `OTEL_*` variable
changes the resource, the destination, or the batching (Instrumentation and dependencies,
statement 3). The log records hold exactly the fields of the stdout lines, and this is the only
module that imports the log modules of OpenTelemetry Python, which are not declared stable
(Content, statement 4; Signals, statement 4). Exports run in the background, so a request never
waits for one (Reliability).
"""

import logging
import os
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, override

from fastapi import FastAPI
from opentelemetry import trace
from opentelemetry._logs import SeverityNumber
from opentelemetry.context import Context
from opentelemetry.exporter.otlp.proto.common._log_encoder import encode_logs
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.sdk._logs import LoggerProvider, ReadableLogRecord
from opentelemetry.sdk._logs.export import (
    BatchLogRecordProcessor,
    LogRecordExporter,
    LogRecordExportResult,
)
from opentelemetry.sdk.metrics import AlwaysOffExemplarFilter, MeterProvider
from opentelemetry.sdk.metrics.export import MetricExporter, PeriodicExportingMetricReader
from opentelemetry.sdk.metrics.view import DropAggregation, View
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import Event, ReadableSpan, Span, SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter
from opentelemetry.sdk.trace.sampling import ALWAYS_ON, ParentBased
from opentelemetry.trace import NonRecordingSpan, SpanContext, Status, TraceFlags
from opentelemetry.util.types import AttributeValue

from app.platform import (
    MILLISECONDS_PER_SECOND,
    SERVICE_NAME,
    STEP_DURATION_METRIC,
    STEP_METRIC_ATTRIBUTE,
    STEP_SPAN_ATTRIBUTES,
    EventAttributeValue,
)

HTTP_REQUEST_DURATION_METRIC = "http.server.request.duration"
EXCEPTION_EVENT_NAME = "exception"
# The attributes of each metric (telemetry export and dashboards design, Metrics): values from
# fixed sets only, never an identifier or text (LOG-25).
HTTP_METRIC_ATTRIBUTES = frozenset(
    {"http.request.method", "http.route", "http.response.status_code"}
)
STEP_METRIC_ATTRIBUTES = frozenset({STEP_METRIC_ATTRIBUTE})
# The span attributes that may leave the process (LOG-10): a fixed list of the HTTP server
# instrumentation, and the release, the asset versions, the counts, the outcomes, and the LLM
# usage of the step spans (LOG-21). The instrumentation sets others too, such as `url.path`,
# `url.query`, `client.address`, `user_agent.original`, and captured headers, which are dropped
# (LOG-29).
ALLOWED_SPAN_ATTRIBUTES = frozenset(
    {
        "http.request.method",
        "http.route",
        "http.response.status_code",
        "url.scheme",
        "network.protocol.version",
        "error.type",
        *STEP_SPAN_ATTRIBUTES,
    }
)
ALLOWED_EXCEPTION_ATTRIBUTES = frozenset({"exception.type"})
_SERVICE_NAME_KEY = "service.name"
_SERVICE_VERSION_KEY = "service.version"
_NO_NAMES: frozenset[str] = frozenset()
# The defaults of the batch span processor in the OpenTelemetry specification, given here so the
# SDK reads no `OTEL_BSP_*` variable.
_MAX_QUEUE_SIZE = 2048
_MAX_EXPORT_BATCH_SIZE = 512
_SPAN_SCHEDULE_DELAY_MS = 5000
# The default of the batch log record processor in the specification, given here so the SDK
# reads no `OTEL_BLRP_*` variable.
_LOG_SCHEDULE_DELAY_MS = 1000
# The FastAPI instrumentation follows the old HTTP conventions, with `http.server.duration` in
# milliseconds, unless this variable holds `http` when it first reads it (telemetry export and
# dashboards design, Metrics, rule 6). It is the one `OTEL_*` variable that startup accepts.
SEMCONV_STABILITY_VARIABLE = "OTEL_SEMCONV_STABILITY_OPT_IN"
_STABLE_HTTP_CONVENTIONS = "http"
# Every route is traced. An empty list replaces `OTEL_PYTHON_FASTAPI_EXCLUDED_URLS`.
_NO_EXCLUDED_URLS = ""
# The ASGI `receive` and `send` events would add one span each per message, with no meaning of
# their own; backend leaves them out too.
_EXCLUDED_ASGI_SPANS: tuple[Literal["receive", "send"], ...] = ("receive", "send")
_SHUTDOWN_THREAD_NAME = "telemetry-shutdown"
_LOGS_SCOPE_NAME = "app.logs"
# The fields of a stdout line (LOG-09) that become the body and the trace context of a record.
_MESSAGE_FIELD = "message"
_LEVEL_FIELD = "level"
_TRACE_ID_FIELD = "trace_id"
_SPAN_ID_FIELD = "span_id"
_NOT_ATTRIBUTES = frozenset({_MESSAGE_FIELD, _TRACE_ID_FIELD, _SPAN_ID_FIELD})
_NANOSECONDS_PER_SECOND = 1_000_000_000
_HEXADECIMAL_BASE = 16


@dataclass(frozen=True, slots=True)
class TelemetryExporters:
    """Where each signal goes when telemetry is exported.

    Attributes:
        spans: The exporter of finished spans, after the redaction.
        metrics: The exporter of the periodic readings.
        logs: The exporter of the log records, whose fields are those of the stdout lines.
    """

    spans: SpanExporter
    metrics: MetricExporter
    logs: LogRecordExporter


@dataclass(frozen=True, slots=True)
class ExportSchedule:
    """When the background exports run.

    Attributes:
        timeout_ms: The longest wait of one export, and the deadline of the flush at shutdown.
        metric_interval_ms: The time between two readings of the metrics.
    """

    timeout_ms: int
    metric_interval_ms: int


@dataclass(frozen=True, slots=True)
class Telemetry:
    """The providers of the process. They are never installed as globals.

    Attributes:
        tracer_provider: Creates the server span of each request and the step spans.
        meter_provider: Records the metrics; without an exporter it has no reader.
        logger_provider: Queues the exported log records; without an exporter, none.
        is_exported: Whether the providers send anything, so whether shutdown flushes them.
    """

    tracer_provider: TracerProvider
    meter_provider: MeterProvider
    logger_provider: LoggerProvider
    is_exported: bool


class RedactingSpanProcessor(SpanProcessor):
    """Pass finished spans on with only the allow-listed attributes (LOG-29, LOG-30)."""

    def __init__(self, inner: SpanProcessor) -> None:
        """Wrap the processor that exports the spans.

        Args:
            inner: The processor that receives the redacted spans.
        """
        self._inner = inner

    def on_start(self, span: Span, parent_context: Context | None = None) -> None:
        """Pass the started span on unchanged; nothing leaves the process at start."""
        self._inner.on_start(span, parent_context)

    def on_end(self, span: ReadableSpan) -> None:
        """Pass a copy of the finished span with only the allow-listed attributes."""
        self._inner.on_end(redact_span(span))

    def shutdown(self) -> None:
        """Shut the inner processor down, which exports what it still holds."""
        self._inner.shutdown()

    def force_flush(self, timeout_millis: int = 30_000) -> bool:
        """Flush the inner processor.

        Args:
            timeout_millis: The longest wait, in milliseconds.

        Returns:
            Whether every span was flushed in time.
        """
        return self._inner.force_flush(timeout_millis)


def redact_span(span: ReadableSpan) -> ReadableSpan:
    """Return a copy of the span with only the allow-listed attributes and event attributes.

    Returns:
        The copy that may leave the process.
    """
    return ReadableSpan(
        name=span.name,
        context=span.context,
        parent=span.parent,
        resource=span.resource,
        attributes=_select(span.attributes, ALLOWED_SPAN_ATTRIBUTES),
        events=tuple(_redact_event(event) for event in span.events),
        # A link carries attributes of its own; ai-service creates none.
        links=(),
        kind=span.kind,
        # Only the code: the instrumentation copies the error message into the description, and
        # an error message can repeat a value of the request (LOG-29).
        status=Status(span.status.status_code),
        start_time=span.start_time,
        end_time=span.end_time,
        instrumentation_scope=span.instrumentation_scope,
    )


class OtlpLogExporter(LogRecordExporter):
    """Export the queued log records as one OTLP/HTTP request per batch.

    It lives here, because only the telemetry setup module imports the log modules of
    OpenTelemetry Python (ADR-0039, Signals, statement 4). Like the span and metric exporters,
    it sends once through the telemetry client and drops a batch that fails.
    """

    def __init__(self, post: Callable[[bytes], None]) -> None:
        """Keep the function that posts an encoded batch to the logs path.

        Args:
            post: Posts the body once, or raises when the export fails.
        """
        self._post = post
        self._is_shut_down = False

    @override
    def export(self, batch: Sequence[ReadableLogRecord]) -> LogRecordExportResult:
        """Encode the batch and post it once; a failure raises and drops the batch.

        Returns:
            Success, or failure after shutdown, when nothing is sent.
        """
        if self._is_shut_down:
            return LogRecordExportResult.FAILURE
        self._post(encode_logs(batch).SerializeToString())
        return LogRecordExportResult.SUCCESS

    @override
    def shutdown(self) -> None:
        """Refuse every later export, which the specification requires."""
        self._is_shut_down = True

    @override
    def force_flush(self, timeout_millis: int = 30_000) -> bool:
        """Return at once: the exporter keeps no batch of its own.

        Returns:
            Always True.
        """
        return True


class LogRecordExport:
    """Turn the fields of a stdout line into a log record and queue it (`LogExport` port).

    The body is the `message` of LOG-14, `trace_id` and `span_id` become the trace context, and
    every other field is an attribute, so the record holds exactly the fields of the line
    (telemetry export and dashboards design, Logs of backend).
    """

    def __init__(self, logger_provider: LoggerProvider) -> None:
        """Get the logger of the exported lines.

        Args:
            logger_provider: The provider whose batch processor exports the records.
        """
        self._logger = logger_provider.get_logger(_LOGS_SCOPE_NAME)

    def export(
        self, fields: Mapping[str, EventAttributeValue], *, created: float, level_number: int
    ) -> None:
        """Queue one record; the batch processor exports it in the background.

        Args:
            fields: The fields of the line, after the allow-list and the redaction.
            created: When the record was made, in seconds since the epoch.
            level_number: The level of the record, as the `logging` module numbers it.
        """
        self._logger.emit(
            timestamp=round(created * _NANOSECONDS_PER_SECOND),
            context=_line_context(fields),
            severity_number=_severity(level_number),
            severity_text=str(fields[_LEVEL_FIELD]),
            body=str(fields[_MESSAGE_FIELD]),
            attributes={
                name: value for name, value in fields.items() if name not in _NOT_ATTRIBUTES
            },
        )


def build_resource(service_version: str) -> Resource:
    """Build the resource of every signal from fixed values, never from the environment.

    `Resource.create` would merge `OTEL_RESOURCE_ATTRIBUTES` and `OTEL_SERVICE_NAME`, so the
    constructor is used instead (ADR-0039, Instrumentation and dependencies, statement 3).

    Args:
        service_version: The version of the installed ai-service package.

    Returns:
        The resource with `service.name` and `service.version` only.
    """
    return Resource({_SERVICE_NAME_KEY: SERVICE_NAME, _SERVICE_VERSION_KEY: service_version})


def create_telemetry(
    resource: Resource, exporters: TelemetryExporters | None, schedule: ExportSchedule
) -> Telemetry:
    """Create the providers of the process, with background exports when there are exporters.

    Args:
        resource: The fixed resource of every signal.
        exporters: Where the signals go, or None to keep them in the process.
        schedule: The export timeout and the interval of the metric readings.

    Returns:
        The providers. The lifespan shuts them down with `shut_down_telemetry`.
    """
    tracer_provider = TracerProvider(
        sampler=ParentBased(ALWAYS_ON), resource=resource, shutdown_on_exit=False
    )
    readers: list[PeriodicExportingMetricReader] = []
    logger_provider = LoggerProvider(resource=resource, shutdown_on_exit=False)
    if exporters is not None:
        tracer_provider.add_span_processor(
            RedactingSpanProcessor(
                BatchSpanProcessor(
                    exporters.spans,
                    max_queue_size=_MAX_QUEUE_SIZE,
                    schedule_delay_millis=_SPAN_SCHEDULE_DELAY_MS,
                    max_export_batch_size=_MAX_EXPORT_BATCH_SIZE,
                    export_timeout_millis=schedule.timeout_ms,
                )
            )
        )
        readers.append(
            PeriodicExportingMetricReader(
                exporters.metrics,
                export_interval_millis=schedule.metric_interval_ms,
                export_timeout_millis=schedule.timeout_ms,
            )
        )
        logger_provider.add_log_record_processor(
            BatchLogRecordProcessor(
                exporters.logs,
                schedule_delay_millis=_LOG_SCHEDULE_DELAY_MS,
                max_export_batch_size=_MAX_EXPORT_BATCH_SIZE,
                export_timeout_millis=schedule.timeout_ms,
                max_queue_size=_MAX_QUEUE_SIZE,
            )
        )
    meter_provider = MeterProvider(
        metric_readers=readers,
        resource=resource,
        shutdown_on_exit=False,
        views=_views(),
        exemplar_filter=AlwaysOffExemplarFilter(),
    )
    return Telemetry(
        tracer_provider, meter_provider, logger_provider, is_exported=exporters is not None
    )


def instrument_application(app: FastAPI, telemetry: Telemetry) -> None:
    """Start a server span for every request, continuing a valid `traceparent` (LOG-05).

    The instrumentation also records `http.server.request.duration` in seconds, under the
    stable HTTP conventions. It reads their switch once per process, when it first instruments
    an application, so the switch is set first; a value such as `http/dup` would add the old
    metric too, so it is replaced.

    Args:
        app: The application.
        telemetry: The providers that the spans and the request metric go to.
    """
    os.environ[SEMCONV_STABILITY_VARIABLE] = _STABLE_HTTP_CONVENTIONS
    FastAPIInstrumentor.instrument_app(
        app,
        tracer_provider=telemetry.tracer_provider,
        meter_provider=telemetry.meter_provider,
        excluded_urls=_NO_EXCLUDED_URLS,
        exclude_spans=list(_EXCLUDED_ASGI_SPANS),
    )


def shut_down_telemetry(telemetry: Telemetry, timeout_ms: int) -> bool:
    """Flush and shut down the tracer, meter, and logger providers, in order, in one deadline.

    The shutdowns run in a daemon thread, so a destination that blocks never keeps the process
    alive: when the deadline passes, the rest is dropped and the shutdown of the application
    continues (telemetry export and dashboards design, Shutdown). Without export, nothing is
    flushed.

    Args:
        telemetry: The providers.
        timeout_ms: The one deadline of every flush, `OTLP_EXPORT_TIMEOUT_MS`.

    Returns:
        Whether every provider shut down before the deadline.
    """
    if not telemetry.is_exported:
        return True
    finished = threading.Event()

    def shut_down_in_order() -> None:
        telemetry.tracer_provider.shutdown()
        # The wait below keeps the one deadline. A shorter timeout here would make the meter
        # provider raise once the deadline has passed, in a thread that nobody waits for.
        telemetry.meter_provider.shutdown(timeout_millis=timeout_ms)
        telemetry.logger_provider.shutdown()
        finished.set()

    threading.Thread(target=shut_down_in_order, name=_SHUTDOWN_THREAD_NAME, daemon=True).start()
    return finished.wait(timeout_ms / MILLISECONDS_PER_SECOND)


def _line_context(fields: Mapping[str, EventAttributeValue]) -> Context:
    # The trace of the line: the request's, or the one of the process outside a request (LOG-06).
    span_context = SpanContext(
        trace_id=int(str(fields[_TRACE_ID_FIELD]), _HEXADECIMAL_BASE),
        span_id=int(str(fields[_SPAN_ID_FIELD]), _HEXADECIMAL_BASE),
        is_remote=False,
        trace_flags=TraceFlags(TraceFlags.SAMPLED),
    )
    return trace.set_span_in_context(NonRecordingSpan(span_context))


def _severity(level_number: int) -> SeverityNumber:
    # The four levels of LOG-15, as the logging setup names them.
    if level_number >= logging.ERROR:
        return SeverityNumber.ERROR
    if level_number >= logging.WARNING:
        return SeverityNumber.WARN
    if level_number >= logging.INFO:
        return SeverityNumber.INFO
    return SeverityNumber.DEBUG


def _views() -> tuple[View, ...]:
    # A View that matches an instrument replaces the default, so the first View drops every
    # instrument, such as `http.server.active_requests`, and the next two keep the two metrics of
    # ai-service with their own attributes only.
    return (
        View(instrument_name="*", aggregation=DropAggregation()),
        View(
            instrument_name=HTTP_REQUEST_DURATION_METRIC, attribute_keys=set(HTTP_METRIC_ATTRIBUTES)
        ),
        View(instrument_name=STEP_DURATION_METRIC, attribute_keys=set(STEP_METRIC_ATTRIBUTES)),
    )


def _select(
    attributes: Mapping[str, AttributeValue] | None, allowed: frozenset[str]
) -> dict[str, AttributeValue]:
    if attributes is None:
        return {}
    return {name: value for name, value in attributes.items() if name in allowed}


def _redact_event(event: Event) -> Event:
    allowed = ALLOWED_EXCEPTION_ATTRIBUTES if event.name == EXCEPTION_EVENT_NAME else _NO_NAMES
    return Event(
        name=event.name,
        attributes=_select(event.attributes, allowed),
        timestamp=event.timestamp,
    )
