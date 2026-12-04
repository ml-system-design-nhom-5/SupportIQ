"""In-memory fakes of platform: clock, events, trace context, and the network (ARCH-27)."""

import threading
from collections.abc import Generator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from http import HTTPStatus
from types import MappingProxyType
from typing import override

import httpx
from opentelemetry.sdk.metrics.export import MetricExporter, MetricExportResult, MetricsData

from app.platform import (
    EventAttributeValue,
    EventName,
    SpanCount,
    SpanName,
    StepOutcome,
    TraceId,
)
from app.platform.adapters.egress import create_egress_client

FAKE_CLOCK_START = datetime(2026, 11, 13, 9, 0, tzinfo=UTC)
FAKE_TRACE_ID = TraceId("4bf92f3577b34da6a3ce929d0e0e4736")
# Test values of the settings of the LLM call, by environment variable (TEST-18). The keys call
# nothing, and the prices are fixtures, never the prices of the provider.
LLM_ENVIRONMENT: Mapping[str, str] = MappingProxyType(
    {
        "GEMINI_API_KEY": "gemini-key-for-tests",
        "JUDGE_GEMINI_API_KEY": "judge-gemini-key-for-tests",
        "GEMINI_MODEL": "gemini-3.5-flash-lite",
        "LLM_INPUT_PRICE_MICRO_USD_PER_MILLION_TOKENS": "1000",
        "LLM_OUTPUT_PRICE_MICRO_USD_PER_MILLION_TOKENS": "2000",
    }
)


class FakeClock:
    """A clock that only moves when a test moves it, so no test waits (TEST-14)."""

    def __init__(self, start: datetime = FAKE_CLOCK_START) -> None:
        """Start the clock.

        Args:
            start: The first time that `now` returns.
        """
        self._now = start

    def now(self) -> datetime:
        """Return the current fake time."""
        return self._now

    def advance(self, duration_ms: int) -> None:
        """Move the time forward.

        Args:
            duration_ms: How far, in milliseconds.
        """
        self._now += timedelta(milliseconds=duration_ms)


@dataclass(frozen=True, slots=True)
class RecordedEvent:
    """One recorded event.

    Attributes:
        name: The event.
        attributes: Its attributes.
    """

    name: EventName
    attributes: Mapping[str, EventAttributeValue]


@dataclass(slots=True)
class RecordingEventRecorder:
    """Keep every recorded event in order, for assertions on emitted events (TEST-06)."""

    events: list[RecordedEvent] = field(default_factory=list[RecordedEvent])

    def record(self, event: EventName, /, **attributes: EventAttributeValue) -> None:
        """Keep the event.

        Args:
            event: The event.
            **attributes: Its attributes.
        """
        self.events.append(RecordedEvent(event, dict(attributes)))

    def names(self) -> tuple[EventName, ...]:
        """Return the names of the recorded events, in order."""
        return tuple(recorded.name for recorded in self.events)

    def of(self, name: EventName) -> tuple[RecordedEvent, ...]:
        """Return the recorded events with one name, in order.

        Args:
            name: The event to select.
        """
        return tuple(recorded for recorded in self.events if recorded.name is name)


@dataclass(frozen=True, slots=True)
class FixedTraceContext:
    """A trace context that always names the same trace."""

    trace_id: TraceId = FAKE_TRACE_ID

    def current_trace_id(self) -> TraceId:
        """Return the fixed trace ID."""
        return self.trace_id


@dataclass(slots=True)
class RecordedStep:
    """One step span that the pipeline opened, with what it recorded on it.

    Attributes:
        name: The step.
        depth: How many steps were open around it; 0 for a step of the request itself.
        counts: The counts recorded on it.
        outcome: The outcome status, if one was recorded.
        reason_codes: The reason codes of the outcome.
        is_failed: Whether the step was marked as failed (LOG-22).
        llm_usage: The input tokens, output tokens, and cost, if recorded.
    """

    name: SpanName
    depth: int
    counts: dict[SpanCount, int] = field(default_factory=dict[SpanCount, int])
    outcome: str | None = None
    reason_codes: tuple[str, ...] = ()
    is_failed: bool = False
    llm_usage: tuple[int, int, int] | None = None


@dataclass(slots=True)
class RecordingStepTracer:
    """Keep every step span in the order it opened, as a fake of the `StepTracer` port."""

    steps: list[RecordedStep] = field(default_factory=list[RecordedStep])
    open_steps: list[RecordedStep] = field(default_factory=list[RecordedStep])

    @contextmanager
    def step(self, name: SpanName) -> Generator[None]:
        """Keep the step and make it the current one while it runs.

        Yields:
            Nothing.
        """
        recorded = RecordedStep(name, depth=len(self.open_steps))
        self.steps.append(recorded)
        self.open_steps.append(recorded)
        try:
            yield
        finally:
            self.open_steps.pop()

    def record_count(self, count: SpanCount, value: int) -> None:
        """Keep a count of the current step."""
        self.open_steps[-1].counts[count] = value

    def record_outcome(self, status: StrEnum, reason_codes: Sequence[str] = ()) -> None:
        """Keep the outcome of the current step."""
        current = self.open_steps[-1]
        current.outcome = status.value
        current.reason_codes = tuple(reason_codes)

    def record_failure(self, reason_code: str) -> None:
        """Mark the current step as failed with its reason code."""
        self.record_outcome(StepOutcome.FAILED, (reason_code,))
        self.open_steps[-1].is_failed = True

    def record_llm_usage(self, input_tokens: int, output_tokens: int, cost_micro_usd: int) -> None:
        """Keep the LLM usage of the current step."""
        self.open_steps[-1].llm_usage = (input_tokens, output_tokens, cost_micro_usd)

    def names(self) -> tuple[SpanName, ...]:
        """Return the names of the steps, in the order they opened."""
        return tuple(step.name for step in self.steps)

    def of(self, name: SpanName) -> tuple[RecordedStep, ...]:
        """Return the steps with one name, in the order they opened.

        Args:
            name: The step to select.
        """
        return tuple(step for step in self.steps if step.name is name)


class RecordingNetwork(httpx.BaseTransport):
    """A network that keeps every request it gets and answers each with one fixed response.

    It stands in for the transport that opens connections, so no test connects (TEST-16).
    """

    def __init__(
        self, status: HTTPStatus = HTTPStatus.OK, headers: Mapping[str, str] | None = None
    ) -> None:
        """Set the response.

        Args:
            status: The status of every response.
            headers: The headers of every response; none when None.
        """
        self.requests: list[httpx.Request] = []
        self.closed = False
        self._status = status
        self._headers = dict(headers or {})

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        """Keep the request and answer it.

        Args:
            request: The request.

        Returns:
            The fixed response.
        """
        self.requests.append(request)
        return httpx.Response(self._status, headers=self._headers, request=request)

    def close(self) -> None:
        """Record that the network was closed."""
        self.closed = True


class FailingNetwork(httpx.BaseTransport):
    """A network that fails every request with a connection error, as a destination that is down."""

    def __init__(self) -> None:
        """Start without requests."""
        self.requests: list[httpx.Request] = []

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        """Keep the request and fail it.

        Args:
            request: The request.

        Raises:
            httpx.ConnectError: Always.
        """
        self.requests.append(request)
        message = "the destination is down"
        raise httpx.ConnectError(message, request=request)


class BlockingNetwork(httpx.BaseTransport):
    """A network that holds every request until the test releases it, as a slow destination."""

    def __init__(self) -> None:
        """Start blocked."""
        self.released = threading.Event()
        self.entered = threading.Event()

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        """Wait until the test releases the network, then answer.

        Args:
            request: The request.

        Returns:
            A `200` response.
        """
        self.entered.set()
        self.released.wait()
        return httpx.Response(HTTPStatus.OK, request=request)


class RecordingMetricExporter(MetricExporter):
    """Keep every collection of the metric reader, as an in-memory exporter."""

    def __init__(self) -> None:
        """Start without collections, with the default temporality and aggregation."""
        super().__init__()
        self.collections: list[MetricsData] = []

    @override
    def export(
        self, metrics_data: MetricsData, timeout_millis: float = 10_000, **kwargs: object
    ) -> MetricExportResult:
        """Keep the collection.

        Returns:
            Success.
        """
        self.collections.append(metrics_data)
        return MetricExportResult.SUCCESS

    @override
    def shutdown(self, timeout_millis: float = 30_000, **kwargs: object) -> None:
        """Do nothing: the collections stay readable."""

    @override
    def force_flush(self, timeout_millis: float = 10_000) -> bool:
        """Return at once.

        Returns:
            True.
        """
        return True

    def metric_names(self) -> set[str]:
        """Return the names of every metric that was exported."""
        return {
            metric.name
            for data in self.collections
            for resource_metrics in data.resource_metrics
            for scope_metrics in resource_metrics.scope_metrics
            for metric in scope_metrics.metrics
        }


@dataclass(slots=True)
class RecordingEgressClientFactory:
    """Create clients with the real `create_egress_client`, and keep each one.

    A test puts it in place of the factory where the composition root calls it, so the test
    checks the very client that the composition root creates.

    Attributes:
        created: Each created client, with the list of hosts it was bound to, in order.
    """

    created: list[tuple[frozenset[str], httpx.Client]] = field(
        default_factory=list[tuple[frozenset[str], httpx.Client]]
    )

    def __call__(
        self, hosts: frozenset[str], network: httpx.BaseTransport | None = None
    ) -> httpx.Client:
        """Create a client with the real factory and keep it.

        Args:
            hosts: The one list of the allow-list that the client is bound to.
            network: The network transport; a real one when None.

        Returns:
            The client.
        """
        client = create_egress_client(hosts, network)
        self.created.append((hosts, client))
        return client
