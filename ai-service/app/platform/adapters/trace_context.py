"""The trace ID of the current request, for log lines and Problem Details (LOG-04).

The FastAPI instrumentation of the telemetry setup module starts the server span of each
request, continuing a valid `traceparent` or starting a new trace, so a `traceparent` is parsed
in one place only (ADR-0039, Instrumentation and dependencies, statement 2). This module only
reads the trace ID of the current span.
"""

from opentelemetry import trace

from app.platform.domain import TRACE_ID_FORMAT, TraceId

# The trace ID of work outside every request. The instrumentation gives each request a span,
# so a body carries it only when the application is not instrumented: a defect.
NO_TRACE_ID = TraceId("0" * 32)


class OpenTelemetryTraceContext:
    """Implement the `TraceContext` port with the current OpenTelemetry span context."""

    def current_trace_id(self) -> TraceId:
        """Return the trace ID of the current request, continued or started (LOG-04)."""
        span_context = trace.get_current_span().get_span_context()
        if not span_context.is_valid:
            return NO_TRACE_ID
        return TraceId(format(span_context.trace_id, TRACE_ID_FORMAT))
