"""The trace context names the trace of the current span, or no trace outside one (LOG-04).

The FastAPI instrumentation continues a valid `traceparent`; the tests of the wired application
cover that (`tests/integration/platform/test_web.py`).
"""

from opentelemetry.sdk.trace import TracerProvider

from app.platform.adapters.trace_context import NO_TRACE_ID, OpenTelemetryTraceContext


def test_the_trace_context_names_the_trace_of_the_current_span() -> None:
    tracer = TracerProvider(shutdown_on_exit=False).get_tracer("test")

    with tracer.start_as_current_span("request") as span:
        trace_id = OpenTelemetryTraceContext().current_trace_id()

    assert trace_id == format(span.get_span_context().trace_id, "032x")
    assert trace_id != NO_TRACE_ID


def test_outside_a_span_the_trace_context_names_no_trace() -> None:
    assert OpenTelemetryTraceContext().current_trace_id() == NO_TRACE_ID
