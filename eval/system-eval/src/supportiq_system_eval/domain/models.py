"""Immutable domain models for specialized-tool whole-system NFR evaluation."""

from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

__all__ = (
    "ConsoleCostReport",
    "ContainerMemoryReading",
    "DependencyAuditReport",
    "DockerMemorySnapshot",
    "GateReferenceSummary",
    "GitleaksReport",
    "JunitSuiteReport",
    "JunitTestCaseOutcome",
    "K6LoadSummary",
    "MlCandidateSummary",
    "MlEvalSummary",
    "PlaywrightReport",
    "RedteamReport",
    "RetrievalReferenceSummary",
    "SchemathesisReport",
    "StatusSummaryCounts",
    "SystemEvalStatus",
    "SystemEvaluationBundle",
    "SystemEvaluationReport",
    "SystemNfrRow",
    "ToolSummaryRow",
    "UserStudyPair",
    "UserStudySummary",
)


class SystemEvalStatus(StrEnum):
    """Verification outcome status in the 12-row System NFR Coverage Matrix."""

    PASS = "PASS"  # noqa: S105  # evaluation status label
    FAIL = "FAIL"
    PARTIAL = "PARTIAL"
    GATE_REF = "GATE_REF"
    NOT_EVALUATED = "NOT_EVALUATED"


@dataclass(frozen=True, slots=True)
class GateReferenceSummary:
    """Verified offline release gate record parsed from `gate-run.json`."""

    release_id: str
    escalation_passed: int
    escalation_total: int
    guardrails_passed: int
    guardrails_total: int
    llm_calls: int
    outcome: str


@dataclass(frozen=True, slots=True)
class RetrievalReferenceSummary:
    """Verified NFR-03 retrieval summary parsed from `supportiq-retrieval-eval --json-out`."""

    dataset_name: str
    overall_recall_at_3_base: float
    overall_recall_at_3_reranked: float
    lifecycle_passed: int
    lifecycle_total: int
    passed_target: bool


@dataclass(frozen=True, slots=True)
class MlCandidateSummary:
    """Single evaluated intent classifier read from `supportiq-benchmark --json-out`."""

    model_id: str
    display_name: str
    is_baseline: bool
    is_evaluated: bool
    score_kind: str | None
    macro_f1_present: float | None
    accuracy: float | None
    noisy_macro_f1: float | None
    noisy_drop: float | None
    oos_flagged_rate: float | None
    latency_p95_ms: float | None


@dataclass(frozen=True, slots=True)
class MlEvalSummary:
    """Parsed intent benchmark summary emitted by `supportiq-benchmark --json-out`."""

    dataset_name: str
    candidates: tuple[MlCandidateSummary, ...]


@dataclass(frozen=True, slots=True)
class K6LoadSummary:
    """Parsed load-test metrics from Grafana `k6 --summary-export`.

    `error_rate` is a ratio in `[0.0, 1.0]`.
    """

    source_name: str
    vus_max: int
    sample_count: int
    p50_ms: float
    p95_ms: float
    error_rate: float


@dataclass(frozen=True, slots=True)
class ContainerMemoryReading:
    """Single container memory observation from `docker stats --no-stream --format json`."""

    container_name: str
    used_mib: float


@dataclass(frozen=True, slots=True)
class DockerMemorySnapshot:
    """Aggregate stack RAM footprint from `docker stats --no-stream --format json`."""

    readings: tuple[ContainerMemoryReading, ...]
    total_used_mib: float


@dataclass(frozen=True, slots=True)
class JunitTestCaseOutcome:
    """Single test case verdict parsed from a standard JUnit XML report."""

    classname: str
    name: str
    status: Literal["passed", "failed", "error", "skipped"]


@dataclass(frozen=True, slots=True)
class JunitSuiteReport:
    """Standard JUnit XML test suite emitted by `pytest --junitxml`."""

    source_name: str
    cases: tuple[JunitTestCaseOutcome, ...]


@dataclass(frozen=True, slots=True)
class SchemathesisReport:
    """OpenAPI contract fuzzing summary parsed from Schemathesis JUnit XML or JSON."""

    source_name: str
    checks_total: int
    checks_passed: int
    checks_failed: int
    skipped_count: int


@dataclass(frozen=True, slots=True)
class GitleaksReport:
    """Repository secret-scan findings summary parsed from `gitleaks --report-format json`."""

    finding_count: int
    rule_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class DependencyAuditReport:
    """Vulnerability counts parsed from `pip-audit --format json` or `pnpm audit --json`."""

    source_name: str
    tool_name: str
    package_count: int
    high_or_critical_count: int
    total_vulnerability_count: int


@dataclass(frozen=True, slots=True)
class RedteamReport:
    """Prompt-injection and jailbreak probe summary from `promptfoo` or `garak`."""

    source_name: str
    tool_name: str
    probe_count: int
    attack_success_count: int
    leak_count: int


@dataclass(frozen=True, slots=True)
class PlaywrightReport:
    """UI E2E action verification counts parsed from Playwright JSON or JUnit XML."""

    passed_count: int
    failed_count: int
    flaky_count: int
    skipped_count: int


@dataclass(frozen=True, slots=True)
class ConsoleCostReport:
    """Recorded LLM cost and workflow counts from `GET /v1/console/reports`."""

    ticket_count: int
    llm_call_count: int
    total_cost_micro_usd: int
    average_cost_micro_usd: float
    e2e_p50_ms: float | None
    e2e_p95_ms: float | None
    approve_count: int
    edit_count: int
    reject_count: int
    assisted_closed_count: int
    manual_closed_count: int


@dataclass(frozen=True, slots=True)
class UserStudyPair:
    """One paired manual vs assisted handling-time observation from `decisions` export."""

    study_pair_id: str
    manual_handling_ms: float
    assisted_handling_ms: float


@dataclass(frozen=True, slots=True)
class UserStudySummary:
    """Statistical summary for paired NFR-11 handling-time study and decision rates."""

    source_name: str
    pair_count: int
    manual_median_ms: float
    assisted_median_ms: float
    time_reduction_percent: float
    wilcoxon_statistic: float
    wilcoxon_p_value: float
    approve_count: int
    edit_count: int
    reject_count: int


@dataclass(frozen=True, slots=True)
class SystemEvaluationBundle:
    """All external specialized-tool reports supplied to `supportiq-system-eval`."""

    ml_eval: MlEvalSummary | None = None
    retrieval_eval: RetrievalReferenceSummary | None = None
    gate_run: GateReferenceSummary | None = None
    k6_summaries: tuple[K6LoadSummary, ...] = ()
    docker_memory: DockerMemorySnapshot | None = None
    junit_suites: tuple[JunitSuiteReport, ...] = ()
    schemathesis_reports: tuple[SchemathesisReport, ...] = ()
    gitleaks: GitleaksReport | None = None
    audit_reports: tuple[DependencyAuditReport, ...] = ()
    redteam_reports: tuple[RedteamReport, ...] = ()
    playwright: PlaywrightReport | None = None
    console_report: ConsoleCostReport | None = None
    user_study: UserStudySummary | None = None


@dataclass(frozen=True, slots=True)
class ToolSummaryRow:
    """One specialized-tool verification entry rendered in Tool Summary Table."""

    tool_name: str
    source_label: str
    summary_text: str
    passed: bool


@dataclass(frozen=True, slots=True)
class SystemNfrRow:
    """One row of the 12-row System NFR Coverage Matrix."""

    requirement_id: str
    attribute: str
    target: str
    tool_sources: str
    observed: str
    status: SystemEvalStatus


@dataclass(frozen=True, slots=True)
class StatusSummaryCounts:
    """Counts across the 11 individual NFR rows in the System NFR Matrix."""

    pass_count: int
    fail_count: int
    partial_count: int
    gate_ref_count: int
    not_evaluated_count: int


@dataclass(frozen=True, slots=True)
class SystemEvaluationReport:
    """Completed system NFR evaluation ready for stdout display or JSON export."""

    tool_rows: tuple[ToolSummaryRow, ...]
    nfr_rows: tuple[SystemNfrRow, ...]
    status_counts: StatusSummaryCounts
    rendered_report: str
    user_study: UserStudySummary | None = None
