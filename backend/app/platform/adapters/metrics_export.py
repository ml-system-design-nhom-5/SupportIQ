"""The metrics of backend: instruments, Views, the meter provider, and its exporter (LOG-24).

Each metric of the design's Metrics table has one `MetricSpec`. The same specs create the
instruments of `OpenTelemetryMetricRecorder` and the Views of the meter provider, so a View
keeps only the attributes of its metric, and every other instrument, such as the active
requests and body sizes of the FastAPI instrumentation, is dropped before export (LOG-25;
telemetry export and dashboards design, Metrics, rule 2). Every reader and exporter gets its
settings as arguments, so no `OTEL_*` variable changes the interval or the temporality.
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import assert_never

from opentelemetry import metrics
from opentelemetry.exporter.otlp.proto.http import Compression
from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.sdk.metrics import (
    AlwaysOffExemplarFilter,
    Counter,
    Histogram,
    MeterProvider,
    ObservableCounter,
    ObservableGauge,
    ObservableUpDownCounter,
    UpDownCounter,
)
from opentelemetry.sdk.metrics.export import (
    AggregationTemporality,
    MetricExporter,
    MetricReader,
    PeriodicExportingMetricReader,
)
from opentelemetry.sdk.metrics.view import (
    Aggregation,
    DropAggregation,
    ExplicitBucketHistogramAggregation,
    SumAggregation,
    View,
)
from opentelemetry.sdk.resources import Resource

from app.platform.adapters.telemetry import (
    METRICS_PATH,
    export_headers,
    export_session,
    signal_endpoint,
)
from app.platform.domain import (
    MILLISECONDS_PER_SECOND,
    MaskType,
    MetricAttribute,
    MetricName,
    PipelineStep,
    PseudonymizationOutcome,
    TokenDirection,
)

HTTP_SERVER_DURATION = "http.server.request.duration"
# The bucket bounds of each histogram. `supportiq.suggestion.duration` has the targets of
# NFR-08, 4 s and 12 s, as bounds, so the panels compare p50 and p95 with them without
# interpolating across a target (Metrics, rule 4). `http.server.request.duration` has the
# bounds that the HTTP semantic conventions recommend.
HTTP_SERVER_DURATION_BOUNDS_S = (
    0.005, 0.01, 0.025, 0.05, 0.075, 0.1, 0.25, 0.5, 0.75, 1.0, 2.5, 5.0, 7.5, 10.0
)  # fmt: skip
SUGGESTION_DURATION_BOUNDS_S = (
    0.5, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0, 12.0, 15.0, 20.0, 30.0, 60.0
)  # fmt: skip
PIPELINE_STEP_DURATION_BOUNDS_MS = (
    50.0, 100.0, 250.0, 500.0, 1_000.0, 2_000.0, 3_000.0, 4_000.0, 6_000.0, 8_000.0,
    10_000.0, 12_000.0, 15_000.0, 20_000.0,
)  # fmt: skip
TICKET_HANDLING_DURATION_BOUNDS_S = (
    30.0, 60.0, 120.0, 300.0, 600.0, 900.0, 1_800.0, 3_600.0, 7_200.0, 14_400.0, 28_800.0,
    86_400.0,
)  # fmt: skip
_METER_NAME = "app.metrics"
# Cumulative, as Prometheus and Grafana Cloud expect, for every kind of instrument.
_CUMULATIVE: dict[type, AggregationTemporality] = dict.fromkeys(
    (
        Counter,
        UpDownCounter,
        Histogram,
        ObservableCounter,
        ObservableUpDownCounter,
        ObservableGauge,
    ),
    AggregationTemporality.CUMULATIVE,
)


class InstrumentKind(StrEnum):
    """The kinds of instrument that backend creates."""

    COUNTER = "counter"
    HISTOGRAM = "histogram"


@dataclass(frozen=True, slots=True)
class MetricSpec:
    """One metric of the design's Metrics table, as it is created and kept (LOG-23, LOG-24).

    Attributes:
        name: The OTLP name.
        unit: The unit, in UCUM or as an annotation in braces.
        description: What the metric counts or measures.
        attribute_keys: The only attributes that the View keeps.
        bucket_bounds: The bucket bounds of a histogram; empty for a counter.
    """

    name: str
    unit: str
    description: str
    attribute_keys: frozenset[str]
    bucket_bounds: tuple[float, ...] = ()

    @property
    def kind(self) -> InstrumentKind:
        """Return whether the metric is a histogram or a counter."""
        return InstrumentKind.HISTOGRAM if self.bucket_bounds else InstrumentKind.COUNTER


def _keys(*attributes: MetricAttribute) -> frozenset[str]:
    return frozenset(attribute.value for attribute in attributes)


HTTP_SERVER_DURATION_SPEC = MetricSpec(
    HTTP_SERVER_DURATION,
    "s",
    "Duration of HTTP server requests, recorded by the FastAPI instrumentation.",
    frozenset({"http.request.method", "http.route", "http.response.status_code"}),
    HTTP_SERVER_DURATION_BOUNDS_S,
)
SUGGESTION_DURATION_SPEC = MetricSpec(
    MetricName.SUGGESTION_DURATION.value,
    "s",
    "From the creation of a suggestion to the end of its draft part.",
    _keys(MetricAttribute.TRIGGER, MetricAttribute.DRAFT_STATUS),
    SUGGESTION_DURATION_BOUNDS_S,
)
PIPELINE_STEP_DURATION_SPEC = MetricSpec(
    MetricName.PIPELINE_STEP_DURATION.value,
    "ms",
    "Duration of one ai-service step, from the step_latencies of its response.",
    _keys(MetricAttribute.STEP),
    PIPELINE_STEP_DURATION_BOUNDS_MS,
)
SUGGESTION_OUTCOMES_SPEC = MetricSpec(
    MetricName.SUGGESTION_OUTCOMES.value,
    "{suggestion}",
    "Draft parts of suggestions that ended, by final status.",
    _keys(MetricAttribute.DRAFT_STATUS),
)
SUGGESTION_REASON_CODES_SPEC = MetricSpec(
    MetricName.SUGGESTION_REASON_CODES.value,
    "{reason_code}",
    "AI reason codes of draft parts that ended, once per reason code.",
    _keys(MetricAttribute.REASON_CODE),
)
LLM_TOKENS_SPEC = MetricSpec(
    MetricName.LLM_TOKENS.value,
    "{token}",
    "LLM tokens of stored draft responses, by direction.",
    _keys(MetricAttribute.DIRECTION),
)
LLM_COST_SPEC = MetricSpec(
    MetricName.LLM_COST.value,
    "{micro-USD}",
    "LLM cost of stored draft responses, in millionths of a US dollar.",
    frozenset(),
)
AI_SERVICE_UNAVAILABLE_SPEC = MetricSpec(
    MetricName.AI_SERVICE_UNAVAILABLE.value,
    "{event}",
    "Calls to ai-service that failed or broke the contract.",
    frozenset(),
)
STAFF_DECISIONS_SPEC = MetricSpec(
    MetricName.STAFF_DECISIONS.value,
    "{decision}",
    "Committed staff decisions, by decision type and intent.",
    _keys(MetricAttribute.DECISION, MetricAttribute.INTENT),
)
STAFF_REASON_CODES_SPEC = MetricSpec(
    MetricName.STAFF_REASON_CODES.value,
    "{reason_code}",
    "Staff reason codes of committed decisions, once per reason code.",
    _keys(MetricAttribute.DECISION, MetricAttribute.REASON_CODE),
)
TICKET_HANDLING_DURATION_SPEC = MetricSpec(
    MetricName.TICKET_HANDLING_DURATION.value,
    "s",
    "From the first view of a ticket to its reply, by handling mode.",
    _keys(MetricAttribute.MODE),
    TICKET_HANDLING_DURATION_BOUNDS_S,
)
PSEUDONYMIZATION_OUTCOMES_SPEC = MetricSpec(
    MetricName.PSEUDONYMIZATION_OUTCOMES.value,
    "{message}",
    "Messages whose pseudonymization ended, by outcome.",
    _keys(MetricAttribute.OUTCOME),
)
MASKING_APPLIED_SPEC = MetricSpec(
    MetricName.MASKING_APPLIED.value,
    "{mask}",
    "Masks that ai-service applied before an LLM call, by type.",
    _keys(MetricAttribute.TYPE),
)
LEASE_EXPIRATIONS_SPEC = MetricSpec(
    MetricName.SUGGESTION_JOB_LEASE_EXPIRATIONS.value,
    "{job}",
    "Suggestion jobs whose lease expired.",
    frozenset(),
)
# Every metric that leaves backend, the 14 rows of the Metrics table.
METRIC_SPECS = (
    HTTP_SERVER_DURATION_SPEC,
    SUGGESTION_DURATION_SPEC,
    PIPELINE_STEP_DURATION_SPEC,
    SUGGESTION_OUTCOMES_SPEC,
    SUGGESTION_REASON_CODES_SPEC,
    LLM_TOKENS_SPEC,
    LLM_COST_SPEC,
    AI_SERVICE_UNAVAILABLE_SPEC,
    STAFF_DECISIONS_SPEC,
    STAFF_REASON_CODES_SPEC,
    TICKET_HANDLING_DURATION_SPEC,
    PSEUDONYMIZATION_OUTCOMES_SPEC,
    MASKING_APPLIED_SPEC,
    LEASE_EXPIRATIONS_SPEC,
)


class OpenTelemetryMetricRecorder:
    """Implement the five metrics ports with the meter provider of the process.

    The ports are `SuggestionMetrics`, `AiServiceMetrics`, `JobMetrics`,
    `PseudonymizationMetrics`, and `StaffMetrics`, split by the code that uses them (ARCH-26).
    Every attribute value is the value of an enumeration member, never an identifier or text
    (LOG-25). The Views of `create_meter_provider` keep only the attributes of each metric.
    """

    def __init__(self, meter_provider: metrics.MeterProvider) -> None:
        """Create the instruments of every metric that backend records itself.

        Args:
            meter_provider: The meter provider of the process; without a reader, no reading
                leaves the process.
        """
        meter = meter_provider.get_meter(_METER_NAME)
        self._suggestion_duration = _histogram(meter, SUGGESTION_DURATION_SPEC)
        self._pipeline_step_duration = _histogram(meter, PIPELINE_STEP_DURATION_SPEC)
        self._suggestion_outcomes = _counter(meter, SUGGESTION_OUTCOMES_SPEC)
        self._suggestion_reason_codes = _counter(meter, SUGGESTION_REASON_CODES_SPEC)
        self._llm_tokens = _counter(meter, LLM_TOKENS_SPEC)
        self._llm_cost = _counter(meter, LLM_COST_SPEC)
        self._ai_service_unavailable = _counter(meter, AI_SERVICE_UNAVAILABLE_SPEC)
        self._staff_decisions = _counter(meter, STAFF_DECISIONS_SPEC)
        self._staff_reason_codes = _counter(meter, STAFF_REASON_CODES_SPEC)
        self._ticket_handling_duration = _histogram(meter, TICKET_HANDLING_DURATION_SPEC)
        self._pseudonymization_outcomes = _counter(meter, PSEUDONYMIZATION_OUTCOMES_SPEC)
        self._masking_applied = _counter(meter, MASKING_APPLIED_SPEC)
        self._lease_expirations = _counter(meter, LEASE_EXPIRATIONS_SPEC)

    def record_suggestion_duration(
        self, trigger: StrEnum, draft_status: StrEnum, duration_ms: int
    ) -> None:
        """Record `supportiq.suggestion.duration`, in seconds."""
        self._suggestion_duration.record(
            duration_ms / MILLISECONDS_PER_SECOND,
            {
                MetricAttribute.TRIGGER.value: trigger.value,
                MetricAttribute.DRAFT_STATUS.value: draft_status.value,
            },
        )

    def record_pipeline_step_duration(self, step: PipelineStep, duration_ms: int) -> None:
        """Record `supportiq.pipeline.step.duration`."""
        self._pipeline_step_duration.record(duration_ms, {MetricAttribute.STEP.value: step.value})

    def record_suggestion_outcome(self, draft_status: StrEnum) -> None:
        """Count `supportiq.suggestion.outcomes` once."""
        self._suggestion_outcomes.add(1, {MetricAttribute.DRAFT_STATUS.value: draft_status.value})

    def record_suggestion_reason_code(self, reason_code: StrEnum) -> None:
        """Count `supportiq.suggestion.reason_codes` once."""
        self._suggestion_reason_codes.add(1, {MetricAttribute.REASON_CODE.value: reason_code.value})

    def record_llm_tokens(self, direction: TokenDirection, token_count: int) -> None:
        """Add the tokens of one direction to `supportiq.llm.tokens`."""
        self._llm_tokens.add(token_count, {MetricAttribute.DIRECTION.value: direction.value})

    def record_llm_cost(self, cost_micro_usd: int) -> None:
        """Add the cost to `supportiq.llm.cost`, in millionths of a US dollar."""
        self._llm_cost.add(cost_micro_usd)

    def record_ai_service_unavailable(self) -> None:
        """Count `supportiq.ai_service.unavailable` once."""
        self._ai_service_unavailable.add(1)

    def record_staff_decision(self, decision: StrEnum, intent: StrEnum | None) -> None:
        """Count `supportiq.staff.decisions` once; without `intent` when it has none."""
        attributes = {MetricAttribute.DECISION.value: decision.value}
        if intent is not None:
            attributes[MetricAttribute.INTENT.value] = intent.value
        self._staff_decisions.add(1, attributes)

    def record_staff_reason_code(self, decision: StrEnum, reason_code: StrEnum) -> None:
        """Count `supportiq.staff.reason_codes` once."""
        self._staff_reason_codes.add(
            1,
            {
                MetricAttribute.DECISION.value: decision.value,
                MetricAttribute.REASON_CODE.value: reason_code.value,
            },
        )

    def record_ticket_handling_duration(self, mode: StrEnum, duration_ms: int) -> None:
        """Record `supportiq.ticket.handling.duration`, in seconds."""
        self._ticket_handling_duration.record(
            duration_ms / MILLISECONDS_PER_SECOND, {MetricAttribute.MODE.value: mode.value}
        )

    def record_pseudonymization_outcome(self, outcome: PseudonymizationOutcome) -> None:
        """Count `supportiq.pseudonymization.outcomes` once."""
        self._pseudonymization_outcomes.add(1, {MetricAttribute.OUTCOME.value: outcome.value})

    def record_masks_applied(self, mask_type: MaskType, mask_count: int) -> None:
        """Add the masks of one type to `supportiq.masking.applied`."""
        self._masking_applied.add(mask_count, {MetricAttribute.TYPE.value: mask_type.value})

    def record_lease_expiration(self) -> None:
        """Count `supportiq.suggestion_job.lease_expirations` once."""
        self._lease_expirations.add(1)


def create_otlp_metric_exporter(
    endpoint: str, *, timeout_ms: int, authorization: str | None
) -> MetricExporter:
    """Create the OTLP/HTTP exporter of metric readings, with cumulative temporality.

    Args:
        endpoint: The base URL of the destination; the exporter adds `/v1/metrics`.
        timeout_ms: The longest wait for one export (ERR-09).
        authorization: The value of the `Authorization` header of every export, a secret, or
            None to send no such header.
    """
    return OTLPMetricExporter(
        endpoint=signal_endpoint(endpoint, METRICS_PATH),
        timeout=timeout_ms / MILLISECONDS_PER_SECOND,
        headers=export_headers(authorization),
        compression=Compression.NoCompression,
        session=export_session(),
        preferred_temporality=dict(_CUMULATIVE),
        preferred_aggregation={Histogram: ExplicitBucketHistogramAggregation()},
    )


def create_metric_reader(
    exporter: MetricExporter, *, export_interval_ms: int, export_timeout_ms: int
) -> MetricReader:
    """Create the reader that collects every reading and exports it at a fixed interval.

    Args:
        exporter: Where the readings go.
        export_interval_ms: The time between two exports: one data point per series.
        export_timeout_ms: The longest wait for one export (ERR-09).
    """
    return PeriodicExportingMetricReader(
        exporter,
        export_interval_millis=export_interval_ms,
        export_timeout_millis=export_timeout_ms,
    )


def create_meter_provider(reader: MetricReader | None, resource: Resource) -> MeterProvider:
    """Create the meter provider of the process with the Views of every metric (LOG-25).

    Exemplars are off: an exemplar would keep the attributes that a View drops, with the trace
    ID of the measurement.

    Args:
        reader: The reader that collects the readings, or None to keep them in the process.
        resource: The resource of every metric, from `telemetry_resource`.

    Returns:
        The provider, never installed as a global. The composition root shuts it down.
    """
    return MeterProvider(
        metric_readers=() if reader is None else (reader,),
        resource=resource,
        exemplar_filter=AlwaysOffExemplarFilter(),
        shutdown_on_exit=False,
        views=metric_views(),
    )


def metric_views() -> tuple[View, ...]:
    """Return a View that drops every instrument, then one View per metric of `METRIC_SPECS`.

    Returns:
        The Views. An instrument outside the table matches only the first one, so nothing of
        it is kept.
    """
    return (
        View(instrument_name="*", aggregation=DropAggregation()),
        *(
            View(
                instrument_name=spec.name,
                attribute_keys=set(spec.attribute_keys),
                aggregation=_aggregation(spec),
            )
            for spec in METRIC_SPECS
        ),
    )


def _histogram(meter: metrics.Meter, spec: MetricSpec) -> metrics.Histogram:
    # The bucket bounds come from the View of the metric.
    return meter.create_histogram(spec.name, unit=spec.unit, description=spec.description)


def _counter(meter: metrics.Meter, spec: MetricSpec) -> metrics.Counter:
    return meter.create_counter(spec.name, unit=spec.unit, description=spec.description)


def _aggregation(spec: MetricSpec) -> Aggregation:
    match spec.kind:
        case InstrumentKind.HISTOGRAM:
            return ExplicitBucketHistogramAggregation(boundaries=spec.bucket_bounds)
        case InstrumentKind.COUNTER:
            return SumAggregation()
        case _:
            assert_never(spec.kind)
