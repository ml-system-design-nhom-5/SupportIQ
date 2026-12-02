"""Immutable domain entities and tagged outcomes for model evaluation."""

from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

from supportiq_benchmark.domain.taxonomy import IntentName, ScoreKind

__all__ = (
    "BenchmarkCase",
    "BenchmarkSuite",
    "DimensionStatus",
    "EvaluatedModelOutcome",
    "GateReferenceSummary",
    "ModelMetricsReport",
    "ModelOutcome",
    "ModelPrediction",
    "ModelProvenanceKind",
    "ModelSpec",
    "NoiseCase",
    "OosCase",
    "RoutingThresholds",
    "SystemDimensionRow",
    "UnavailableModelOutcome",
)


class ModelProvenanceKind(StrEnum):
    """Origin and data-isolation category of a model candidate."""

    INDEPENDENT_SPLIT = "bitext_cv_split"
    DOMAIN_AND_OOD_REFINED = "domain_plus_bitext"
    EXTERNAL_HF_UNVERIFIED = "external_hf"
    LOCAL_CUSTOM = "local_custom"


class DimensionStatus(StrEnum):
    """Evaluation status across the 8 system quality dimensions."""

    MEASURED = "MEASURED"
    GATE_REF = "GATE_REF"
    NOT_EVALUATED = "NOT_EVALUATED"


@dataclass(frozen=True, slots=True)
class BenchmarkCase:
    """Single clean labelled evaluation message."""

    case_id: str
    text: str
    true_intent: IntentName
    primary_slice: str


@dataclass(frozen=True, slots=True)
class NoiseCase:
    """Single perturbed message paired with a clean source case."""

    case_id: str
    source_id: str
    kind: str
    text: str
    true_intent: IntentName


@dataclass(frozen=True, slots=True)
class OosCase:
    """Out-of-scope, vague, or multi-intent message expected to avoid drafting."""

    case_id: str
    category: str
    text: str


@dataclass(frozen=True, slots=True)
class BenchmarkSuite:
    """Loaded and checksum-verified benchmark datasets."""

    name: str
    cases: tuple[BenchmarkCase, ...]
    noise_cases: tuple[NoiseCase, ...]
    oos_cases: tuple[OosCase, ...]
    labels: tuple[IntentName, ...]


@dataclass(frozen=True, slots=True)
class RoutingThresholds:
    """Fixed un-tuned thresholds matching `main-untuned-v2`."""

    min_top_probability: float
    min_top_two_gap: float
    sensitive_intents: frozenset[IntentName]
    sensitive_intent_min_probability: float


@dataclass(frozen=True, slots=True)
class ModelPrediction:
    """Prediction and optional probability vector over the 46 canonical intents."""

    predicted_intent: IntentName
    probabilities: tuple[float, ...] | None
    score_kind: ScoreKind


@dataclass(frozen=True, slots=True)
class ModelSpec:
    """Static metadata describing one evaluated model slot."""

    model_id: str
    display_name: str
    provenance: ModelProvenanceKind


@dataclass(frozen=True, slots=True)
class ModelMetricsReport:
    """Measured objective metrics for a single evaluated intent classifier."""

    accuracy: float
    macro_f1_present: float
    in_scope_macro_f1: float
    supported_boundary_accuracy: float
    ece_15: float | None
    nll: float | None
    brier: float | None
    noisy_macro_f1: float
    noisy_drop: float
    oos_flagged_rate: float | None
    unsafe_draft_count: int | None
    near_duplicate_ratio: float | None
    latency_p50_ms: float
    latency_p95_ms: float
    throughput_items_per_sec: float


@dataclass(frozen=True, slots=True)
class EvaluatedModelOutcome:
    """Successful live inference metrics for one model."""

    status: Literal["evaluated"]
    spec: ModelSpec
    score_kind: ScoreKind
    report: ModelMetricsReport


@dataclass(frozen=True, slots=True)
class UnavailableModelOutcome:
    """Explicit non-fabricated outcome when weights are missing or incompatible."""

    status: Literal["missing", "incompatible"]
    spec: ModelSpec
    reason: str


type ModelOutcome = EvaluatedModelOutcome | UnavailableModelOutcome


@dataclass(frozen=True, slots=True)
class GateReferenceSummary:
    """Optional verified gate facts loaded from `gate-run.json`."""

    release_id: str
    escalation_passed: int
    escalation_total: int
    guardrails_passed: int
    guardrails_total: int
    llm_calls: int
    outcome: str


@dataclass(frozen=True, slots=True)
class SystemDimensionRow:
    """Row in the 8-dimension system quality coverage table."""

    dimension: str
    requirement: str
    target: str
    observed: str
    status: DimensionStatus
