"""The ports that every feature uses, created once per process (ARCH-21, ARCH-22)."""

from dataclasses import dataclass

from app.composition_root.telemetry_wiring import Telemetry
from app.idempotency import IdempotencyGuard
from app.platform import (
    Clock,
    EventRecorder,
    IdGenerator,
    StepTracer,
    TraceContext,
)
from app.platform.adapters.metrics_export import OpenTelemetryMetricRecorder
from app.platform.adapters.system_ids import RandomIdGenerator
from app.platform.adapters.telemetry import (
    OpenTelemetryStepTracer,
    OpenTelemetryTraceContext,
)
from app.platform.settings import Settings


@dataclass(frozen=True, slots=True)
class SharedPorts:
    """The ports that every feature uses.

    Attributes:
        ids: Generates the IDs of new records.
        traces: Tells the trace of the work in progress.
        steps: Runs a step of work in a span of its own.
        metrics: Records the metrics of LOG-24, after the transaction of each action commits.
            It implements the five metrics ports; each feature receives only the ports it uses.
    """

    clock: Clock
    events: EventRecorder
    ids: IdGenerator
    traces: TraceContext
    steps: StepTracer
    metrics: OpenTelemetryMetricRecorder
    guard: IdempotencyGuard


def build_shared_ports(
    settings: Settings,
    events: EventRecorder,
    clock: Clock,
    telemetry: Telemetry,
) -> SharedPorts:
    return SharedPorts(
        clock=clock,
        events=events,
        ids=RandomIdGenerator(),
        traces=OpenTelemetryTraceContext(),
        steps=OpenTelemetryStepTracer(telemetry.tracer_provider),
        metrics=OpenTelemetryMetricRecorder(telemetry.meter_provider),
        guard=IdempotencyGuard(clock, settings.idempotency_retention_ms),
    )
