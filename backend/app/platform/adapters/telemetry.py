"""The telemetry setup of backend: providers, exporters, instrumentation, redaction (ADR-0007).

`backend` exports spans, metrics, and log records over OTLP/HTTP to one destination, or keeps
them in the process (telemetry export and dashboards design). Spans are created even when
nothing is exported, so every request has a trace ID for its Problem Details bodies (LOG-04).
Before a finished span reaches the exporter, every attribute that is not allow-listed is
dropped, exception events keep only the error type, and a status keeps only its code. The
FastAPI instrumentation records the raw path and query, which can hold an order ID, so those
attributes never leave the process; the route template does (backend foundation design,
Errors and guardrails). The metrics are in `metrics_export.py`, and the export of the log
records of `logging_setup.py` is in `log_export.py`.

Every provider, processor, reader, and exporter gets its settings as arguments, and the
resource is built from fixed values, so no `OTEL_*` variable changes the resource, the
destination, the intervals, or the temporality (ADR-0039, Instrumentation and dependencies).
Every exporter sends with a session from `export_session`, which takes no proxy, CA bundle, or
credentials from the environment.
"""

import os
import threading
import time
from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import contextmanager

import requests
from fastapi import FastAPI
from opentelemetry import metrics, trace
from opentelemetry.context import Context
from opentelemetry.exporter.otlp.proto.http import Compression
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import (
    Event,
    ReadableSpan,
    Span,
    SpanLimits,
    SpanProcessor,
    TracerProvider,
)
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter
from opentelemetry.sdk.trace.id_generator import RandomIdGenerator
from opentelemetry.sdk.trace.sampling import ALWAYS_ON, ParentBased
from opentelemetry.trace import (
    NonRecordingSpan,
    SpanContext,
    Status,
    StatusCode,
    TraceFlags,
)
from opentelemetry.util.types import AttributeValue
from sqlalchemy.ext.asyncio import AsyncEngine

from app.platform.domain import (
    MILLISECONDS_PER_SECOND,
    SERVICE_NAME,
    TRACE_ID_FORMAT,
    SpanName,
    TraceId,
)

EXCEPTION_EVENT_NAME = "exception"
TICKET_ID_ATTRIBUTE = "ticket_id"
PSEUDONYM_COUNT_ATTRIBUTE = "pseudonym_count"
AI_SERVICE_OPERATION_ATTRIBUTE = "ai_service_operation"
# The trace ID of work without a span. The composition root starts a span for every request
# and every command, so a record carries it only when tracing was not set up.
NO_TRACE_ID = TraceId("0" * 32)
# The span attributes that may leave the process. The FastAPI, ASGI, and SQLAlchemy
# instrumentations set others too, such as `http.target`, `http.url`, `url.path`, `url.query`,
# `client.address`, and `user_agent.original`, which are dropped (LOG-29).
ALLOWED_SPAN_ATTRIBUTES = frozenset(
    {
        "http.method",
        "http.request.method",
        "http.route",
        "http.status_code",
        "http.response.status_code",
        "http.scheme",
        "url.scheme",
        "http.flavor",
        "network.protocol.version",
        "db.system",
        "db.system.name",
        "db.name",
        "db.namespace",
        "db.user",
        "db.statement",
        "db.query.text",
        "db.operation.name",
        "net.peer.name",
        "net.peer.port",
        "server.address",
        "server.port",
        "error.type",
        TICKET_ID_ATTRIBUTE,
        PSEUDONYM_COUNT_ATTRIBUTE,
        AI_SERVICE_OPERATION_ATTRIBUTE,
    }
)
ALLOWED_EXCEPTION_ATTRIBUTES = frozenset({"exception.type"})
# The OTLP/HTTP path of each signal under the base URL of the destination.
TRACES_PATH = "/v1/traces"
METRICS_PATH = "/v1/metrics"
LOGS_PATH = "/v1/logs"
# The instrumentation library reads this variable once per process. `http` alone selects the
# stable HTTP conventions, so the FastAPI instrumentation records `http.server.request.duration`
# in seconds and not the old `http.server.duration` in milliseconds (telemetry design, Metrics,
# rule 6). `http/dup` would record both.
SEMCONV_STABILITY_VARIABLE = "OTEL_SEMCONV_STABILITY_OPT_IN"
SEMCONV_STABILITY_HTTP = "http"
_NO_NAMES: frozenset[str] = frozenset()
_STEP_TRACER_NAME = "app.steps"
_HEXADECIMAL_BASE = 16
_AUTHORIZATION_HEADER = "Authorization"
_SERVICE_NAME_KEY = "service.name"
_SERVICE_VERSION_KEY = "service.version"
_SHUTDOWN_THREAD_NAME = "telemetry-shutdown"
# An empty list of URL patterns: every request is traced and measured.
_NO_EXCLUDED_URLS = ""
# The limits and batch sizes are the documented defaults of the SDK, given as arguments so that
# no `OTEL_*` variable can change them. An attribute value has no length limit, as before. The
# batch processors of 1.45.x keep their export timeout without using it; each exporter has its
# own (`otlp_export_timeout_ms`).
ATTRIBUTE_COUNT_LIMIT = 128
EXPORT_BATCH_SIZE = 512
BATCH_EXPORT_TIMEOUT_MS = 30_000
_SPAN_BATCH_QUEUE_SIZE = 2_048
_SPAN_BATCH_DELAY_MS = 5_000


class OpenTelemetryTraceContext:
    """Implement the `TraceContext` port with the current OpenTelemetry span."""

    def current_trace_id(self) -> TraceId:
        """Return the trace ID of the current span, started or continued (LOG-04, LOG-05)."""
        span_context = trace.get_current_span().get_span_context()
        if not span_context.is_valid:
            return NO_TRACE_ID
        return TraceId(format(span_context.trace_id, TRACE_ID_FORMAT))

    def record_failure(self, error: BaseException) -> None:
        """Mark the current span as failed, with an exception event (LOG-22).

        Args:
            error: What failed. `RedactingSpanProcessor` keeps only its type.
        """
        span = trace.get_current_span()
        span.set_status(Status(StatusCode.ERROR))
        span.record_exception(error)


class OpenTelemetryStepTracer:
    """Implement the `StepTracer` port with the tracer provider of the process."""

    def __init__(self, tracer_provider: TracerProvider) -> None:
        self._tracer = tracer_provider.get_tracer(_STEP_TRACER_NAME)
        self._span_ids = RandomIdGenerator()

    @contextmanager
    def step(self, name: SpanName) -> Generator[None]:
        """Run a step in a span of its own, under the current span (LOG-20).

        Yields:
            Nothing. An exception leaves the span unmarked: an expected refusal is no failure,
            and the exception handler records real failures on the span of the request.
        """
        with self._tracer.start_as_current_span(
            name.value, record_exception=False, set_status_on_exception=False
        ):
            yield

    @contextmanager
    def background_step(self, name: SpanName, trace_id: TraceId) -> Generator[None]:
        """Open the root span of work outside a request, in the trace that queued it (LOG-06).

        Args:
            name: The step.
            trace_id: The trace to join, as 32 hexadecimal characters.

        Yields:
            Nothing. An exception leaves the span unmarked, as in `step`.
        """
        parent = NonRecordingSpan(
            SpanContext(
                trace_id=int(trace_id, _HEXADECIMAL_BASE),
                span_id=self._span_ids.generate_span_id(),
                is_remote=True,
                trace_flags=TraceFlags(TraceFlags.SAMPLED),
            )
        )
        with self._tracer.start_as_current_span(
            name.value,
            context=trace.set_span_in_context(parent),
            record_exception=False,
            set_status_on_exception=False,
        ):
            yield

    def record_ticket(self, ticket_id: str) -> None:
        """Name the ticket of the current step, so a trace is found by its ID (LOG-07).

        Args:
            ticket_id: The ticket, an Internal identifier.
        """
        trace.get_current_span().set_attribute(TICKET_ID_ATTRIBUTE, ticket_id)

    def record_pseudonym_count(self, count: int) -> None:
        """Record how many pseudonyms the current step wrote, never their values (LOG-29).

        Args:
            count: The number of distinct pseudonyms.
        """
        trace.get_current_span().set_attribute(PSEUDONYM_COUNT_ATTRIBUTE, count)

    def record_ai_service_endpoint(self, endpoint: str) -> None:
        """Name the `ai-service` operation that the current step calls.

        Args:
            endpoint: The operation ID, such as `createDraft`.
        """
        trace.get_current_span().set_attribute(AI_SERVICE_OPERATION_ATTRIBUTE, endpoint)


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
        links=span.links,
        kind=span.kind,
        # Only the code: the instrumentations copy the error message into the description, and
        # a driver error can repeat a bound value (LOG-29).
        status=Status(span.status.status_code),
        start_time=span.start_time,
        end_time=span.end_time,
        instrumentation_scope=span.instrumentation_scope,
    )


def telemetry_resource(service_version: str | None) -> Resource:
    """Build the resource of every span, metric, and log record from fixed values.

    `Resource(...)` reads no environment variable, unlike `Resource.create`, which would merge
    `OTEL_RESOURCE_ATTRIBUTES` and `OTEL_SERVICE_NAME` (ADR-0039, Instrumentation and
    dependencies, statement 3).

    Args:
        service_version: The build version of backend, or None before the settings are read.
    """
    attributes: dict[str, AttributeValue] = {_SERVICE_NAME_KEY: SERVICE_NAME}
    if service_version is not None:
        attributes[_SERVICE_VERSION_KEY] = service_version
    return Resource(attributes)


def signal_endpoint(base_endpoint: str, signal_path: str) -> str:
    """Return the URL of one signal under the base URL of the destination.

    Args:
        base_endpoint: The base URL, such as `http://otel-lgtm:4318`, with or without a final
            slash.
        signal_path: The path of the signal, such as `/v1/traces`.
    """
    return base_endpoint.rstrip("/") + signal_path


def export_headers(authorization: str | None) -> dict[str, str]:
    """Return the headers of every export of every signal.

    Args:
        authorization: The value of the `Authorization` header, a secret, or None to send no
            such header.
    """
    return {} if authorization is None else {_AUTHORIZATION_HEADER: authorization}


def export_session() -> requests.Session:
    """Return a new HTTP session for one exporter, which reads nothing from the environment.

    Without it, `requests` would take a proxy from `HTTPS_PROXY`, `HTTP_PROXY`, `ALL_PROXY`, or
    `NO_PROXY`, a CA bundle from `REQUESTS_CA_BUNDLE` or `CURL_CA_BUNDLE`, and an
    `Authorization` header from a `.netrc` file, and the exporter would load a credential
    provider session from `OTEL_PYTHON_EXPORTER_OTLP_HTTP_*_CREDENTIAL_PROVIDER`. Each exporter
    gets its own session, because each exports from its own thread.
    """
    session = requests.Session()
    session.trust_env = False
    return session


def create_otlp_span_exporter(
    endpoint: str, *, timeout_ms: int, authorization: str | None
) -> SpanExporter:
    """Create the OTLP/HTTP exporter of finished spans.

    Args:
        endpoint: The base URL of the destination, such as `http://otel-lgtm:4318`; the
            exporter adds `/v1/traces`.
        timeout_ms: The longest wait for one export (ERR-09).
        authorization: The value of the `Authorization` header of every export, a secret, or
            None to send no such header.
    """
    return OTLPSpanExporter(
        endpoint=signal_endpoint(endpoint, TRACES_PATH),
        timeout=timeout_ms / MILLISECONDS_PER_SECOND,
        headers=export_headers(authorization),
        compression=Compression.NoCompression,
        session=export_session(),
    )


def create_tracer_provider(exporter: SpanExporter | None, resource: Resource) -> TracerProvider:
    """Create the tracer provider of the process; it is never installed as a global.

    Args:
        exporter: Where finished spans go, or None to keep them in the process.
        resource: The resource of every span, from `telemetry_resource`.

    Returns:
        The provider. The composition root shuts it down at shutdown, which flushes it.
    """
    provider = TracerProvider(
        sampler=ParentBased(ALWAYS_ON),
        resource=resource,
        shutdown_on_exit=False,
        id_generator=RandomIdGenerator(),
        span_limits=SpanLimits(
            max_attributes=ATTRIBUTE_COUNT_LIMIT,
            max_events=ATTRIBUTE_COUNT_LIMIT,
            max_links=ATTRIBUTE_COUNT_LIMIT,
            max_span_attributes=ATTRIBUTE_COUNT_LIMIT,
            max_event_attributes=ATTRIBUTE_COUNT_LIMIT,
            max_link_attributes=ATTRIBUTE_COUNT_LIMIT,
            max_attribute_length=SpanLimits.UNSET,
            max_span_attribute_length=SpanLimits.UNSET,
        ),
    )
    if exporter is not None:
        batch = BatchSpanProcessor(
            exporter,
            max_queue_size=_SPAN_BATCH_QUEUE_SIZE,
            schedule_delay_millis=_SPAN_BATCH_DELAY_MS,
            max_export_batch_size=EXPORT_BATCH_SIZE,
            export_timeout_millis=BATCH_EXPORT_TIMEOUT_MS,
        )
        provider.add_span_processor(RedactingSpanProcessor(batch))
    return provider


def shut_down_within(shutdowns: Sequence[Callable[[], object]], deadline_ms: int) -> None:
    """Run each shutdown in order, all within one deadline (telemetry design, Shutdown).

    Shutting a provider down exports what it still holds. The batch processors of the SDK can
    wait longer than any timeout they are given: their flush ignores its timeout
    (https://github.com/open-telemetry/opentelemetry-python/issues/4568). So each shutdown
    runs in a daemon thread; once the deadline passes, the rest is dropped and the caller goes
    on. A flush never keeps the process alive.

    Args:
        shutdowns: The shutdowns, in order: tracer, meter, and logger provider.
        deadline_ms: The time that all of them share, in milliseconds.
    """
    deadline = time.monotonic() + deadline_ms / MILLISECONDS_PER_SECOND
    for shutdown in shutdowns:
        remaining_s = deadline - time.monotonic()
        if remaining_s <= 0:
            return
        worker = threading.Thread(target=shutdown, name=_SHUTDOWN_THREAD_NAME, daemon=True)
        worker.start()
        worker.join(remaining_s)


def instrument_application(
    app: FastAPI, tracer_provider: TracerProvider, meter_provider: metrics.MeterProvider
) -> None:
    """Start a server span for every request, and record its duration (LOG-05, LOG-24).

    The stable HTTP conventions are selected first, because the instrumentation reads the
    choice once per process (telemetry design, Metrics, rule 6). No URL is excluded, given here
    so that `OTEL_PYTHON_FASTAPI_EXCLUDED_URLS` cannot drop a route from the spans and from
    `http.server.request.duration` (ADR-0039, Instrumentation and dependencies, statement 3).
    The headers that `OTEL_INSTRUMENTATION_HTTP_CAPTURE_HEADERS_*` would capture cannot be
    turned off by an argument, because the middleware reads the variables for an empty list
    too; they never leave the process, as neither the span allow-list nor a View keeps them.
    """
    os.environ[SEMCONV_STABILITY_VARIABLE] = SEMCONV_STABILITY_HTTP
    FastAPIInstrumentor.instrument_app(
        app,
        tracer_provider=tracer_provider,
        meter_provider=meter_provider,
        excluded_urls=_NO_EXCLUDED_URLS,
        exclude_spans=["receive", "send"],
    )


def instrument_engine(engine: AsyncEngine, tracer_provider: TracerProvider) -> None:
    """Add a span for every statement of the engine (ADR-0007, statement 1)."""
    SQLAlchemyInstrumentor().instrument(
        engine=engine.sync_engine, tracer_provider=tracer_provider, enable_commenter=False
    )


def uninstrument_engines() -> None:
    """Remove the statement spans at shutdown, so a later start can instrument again."""
    SQLAlchemyInstrumentor().uninstrument()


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
