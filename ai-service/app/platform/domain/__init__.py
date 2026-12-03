"""Domain types of platform: ports and errors that every feature shares (ARCH-19)."""

from app.platform.domain.clock import (
    MILLISECONDS_PER_SECOND,
    TIMESTAMP_PATTERN,
    Clock,
)
from app.platform.domain.errors import (
    AiServiceError,
    ErrorCode,
    InvalidRequestError,
    RequestContractError,
    ResourceNotFoundError,
    ServiceTokenRejectedError,
    UnexpectedFailureError,
)
from app.platform.domain.events import (
    EVENT_DESCRIPTIONS,
    SERVICE_NAME,
    EventAttributeValue,
    EventDescription,
    EventLevel,
    EventName,
    EventRecorder,
)
from app.platform.domain.identity import TRACE_ID_FORMAT, TraceContext, TraceId
from app.platform.domain.log_export import LogExport
from app.platform.domain.readiness import ReadinessProbe
from app.platform.domain.tracing import (
    STEP_DURATION_METRIC,
    STEP_METRIC_ATTRIBUTE,
    STEP_SPAN_ATTRIBUTES,
    SpanCount,
    SpanName,
    StepOutcome,
    StepTracer,
)

__all__ = [
    "EVENT_DESCRIPTIONS",
    "MILLISECONDS_PER_SECOND",
    "SERVICE_NAME",
    "STEP_DURATION_METRIC",
    "STEP_METRIC_ATTRIBUTE",
    "STEP_SPAN_ATTRIBUTES",
    "TIMESTAMP_PATTERN",
    "TRACE_ID_FORMAT",
    "AiServiceError",
    "Clock",
    "ErrorCode",
    "EventAttributeValue",
    "EventDescription",
    "EventLevel",
    "EventName",
    "EventRecorder",
    "InvalidRequestError",
    "LogExport",
    "ReadinessProbe",
    "RequestContractError",
    "ResourceNotFoundError",
    "ServiceTokenRejectedError",
    "SpanCount",
    "SpanName",
    "StepOutcome",
    "StepTracer",
    "TraceContext",
    "TraceId",
    "UnexpectedFailureError",
]
