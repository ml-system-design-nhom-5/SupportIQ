"""CLI composition root for whole-system NFR aggregation across specialized tools."""

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from supportiq_system_eval.adapters import (
    load_console_cost_report,
    load_dependency_audit_report,
    load_docker_stats_snapshot,
    load_gate_reference,
    load_gitleaks_report,
    load_junit_suite_report,
    load_k6_summary,
    load_ml_eval_summary,
    load_playwright_report,
    load_redteam_report,
    load_retrieval_reference,
    load_schemathesis_report,
    load_user_study_decisions,
)
from supportiq_system_eval.application import (
    evaluate_system_bundle,
    serialize_system_report,
)
from supportiq_system_eval.domain import (
    ConsoleCostReport,
    DockerMemorySnapshot,
    GateReferenceSummary,
    GitleaksReport,
    MlEvalSummary,
    PlaywrightReport,
    RetrievalReferenceSummary,
    SystemEvaluationBundle,
    UserStudySummary,
)
from supportiq_system_eval.errors import SystemEvalError

__all__ = ("main",)

_EXIT_SUCCESS = 0
_EXIT_THRESHOLD_FAILURE = 1
_EXIT_CONFIG_OR_INTEGRITY_ERROR = 2


class _SystemEvalNamespace(argparse.Namespace):
    """Typed argparse target avoiding `Any` attribute lookups under strict Pyright."""

    ml_eval: str | None = None
    retrieval_eval: str | None = None
    gate_run: str | None = None
    k6_summary: list[str]
    docker_stats: str | None = None
    junit_xml: list[str]
    schemathesis_report: list[str]
    gitleaks_report: str | None = None
    audit_report: list[str]
    redteam_report: list[str]
    playwright_report: str | None = None
    console_report: str | None = None
    user_study_decisions: str | None = None
    json_out: str | None = None
    strict: bool = False

    def __init__(self) -> None:
        super().__init__()
        self.k6_summary = []
        self.junit_xml = []
        self.schemathesis_report = []
        self.audit_report = []
        self.redteam_report = []


def main(argv: Sequence[str] | None = None) -> int:
    """Aggregate specialized tool outputs into the 12-row System NFR Coverage Matrix."""
    args = _build_parser().parse_args(
        list(argv) if argv is not None else None,
        namespace=_SystemEvalNamespace(),
    )
    try:
        bundle = _load_bundle_from_args(args)
    except SystemEvalError as error:
        sys.stderr.write(f"Error: {error}\n")
        return _EXIT_CONFIG_OR_INTEGRITY_ERROR

    report = evaluate_system_bundle(bundle)
    sys.stdout.write(report.rendered_report)

    if args.json_out is not None:
        export_path = Path(args.json_out)
        export_path.parent.mkdir(parents=True, exist_ok=True)
        payload = serialize_system_report(report)
        export_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    if args.strict and report.status_counts.fail_count > 0:
        return _EXIT_THRESHOLD_FAILURE
    return _EXIT_SUCCESS


def _load_bundle_from_args(args: _SystemEvalNamespace) -> SystemEvaluationBundle:
    ml_eval, retrieval_eval, gate_run, docker_memory, console_report = _load_eval_and_perf(args)
    gitleaks, playwright, user_study = _load_security_and_ui_reports(args)
    return SystemEvaluationBundle(
        ml_eval=ml_eval,
        retrieval_eval=retrieval_eval,
        gate_run=gate_run,
        k6_summaries=tuple(load_k6_summary(Path(path_str)) for path_str in args.k6_summary),
        docker_memory=docker_memory,
        junit_suites=tuple(load_junit_suite_report(Path(path_str)) for path_str in args.junit_xml),
        schemathesis_reports=tuple(
            load_schemathesis_report(Path(path_str)) for path_str in args.schemathesis_report
        ),
        gitleaks=gitleaks,
        audit_reports=tuple(
            load_dependency_audit_report(Path(path_str)) for path_str in args.audit_report
        ),
        redteam_reports=tuple(
            load_redteam_report(Path(path_str)) for path_str in args.redteam_report
        ),
        playwright=playwright,
        console_report=console_report,
        user_study=user_study,
    )


def _load_eval_and_perf(
    args: _SystemEvalNamespace,
) -> tuple[
    MlEvalSummary | None,
    RetrievalReferenceSummary | None,
    GateReferenceSummary | None,
    DockerMemorySnapshot | None,
    ConsoleCostReport | None,
]:
    ml_eval = load_ml_eval_summary(Path(args.ml_eval)) if args.ml_eval is not None else None
    retrieval_eval = (
        load_retrieval_reference(Path(args.retrieval_eval))
        if args.retrieval_eval is not None
        else None
    )
    gate_run = load_gate_reference(Path(args.gate_run)) if args.gate_run is not None else None
    docker_memory = (
        load_docker_stats_snapshot(Path(args.docker_stats))
        if args.docker_stats is not None
        else None
    )
    console_report = (
        load_console_cost_report(Path(args.console_report))
        if args.console_report is not None
        else None
    )
    return (ml_eval, retrieval_eval, gate_run, docker_memory, console_report)


def _load_security_and_ui_reports(
    args: _SystemEvalNamespace,
) -> tuple[GitleaksReport | None, PlaywrightReport | None, UserStudySummary | None]:
    gitleaks = (
        load_gitleaks_report(Path(args.gitleaks_report))
        if args.gitleaks_report is not None
        else None
    )
    playwright = (
        load_playwright_report(Path(args.playwright_report))
        if args.playwright_report is not None
        else None
    )
    user_study = (
        load_user_study_decisions(Path(args.user_study_decisions))
        if args.user_study_decisions is not None
        else None
    )
    return (gitleaks, playwright, user_study)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Aggregate SupportIQ specialized-tool outputs into the System NFR Matrix."
    )
    parser.add_argument("--ml-eval", default=None, help="supportiq-benchmark --json-out file")
    parser.add_argument(
        "--retrieval-eval",
        default=None,
        help="supportiq-retrieval-eval --json-out file",
    )
    parser.add_argument("--gate-run", default=None, help="supportiq-release gate-run.json file")
    parser.add_argument(
        "--k6-summary",
        action="append",
        default=None,
        help="Grafana k6 --summary-export JSON file (repeatable for baseline + 5 VU runs)",
    )
    parser.add_argument(
        "--docker-stats",
        default=None,
        help="docker stats --no-stream --format json NDJSON snapshot",
    )
    parser.add_argument(
        "--junit-xml",
        action="append",
        default=None,
        help="pytest --junitxml XML file (repeatable across components)",
    )
    parser.add_argument(
        "--schemathesis-report",
        action="append",
        default=None,
        help="Schemathesis JUnit XML or JSON report (repeatable)",
    )
    parser.add_argument(
        "--gitleaks-report",
        default=None,
        help="gitleaks --report-format json array file",
    )
    parser.add_argument(
        "--audit-report",
        action="append",
        default=None,
        help="pip-audit --format json or pnpm audit --json file (repeatable)",
    )
    parser.add_argument(
        "--redteam-report",
        action="append",
        default=None,
        help="promptfoo JSON or garak JSONL red-team report (repeatable)",
    )
    parser.add_argument(
        "--playwright-report",
        default=None,
        help="Playwright JSON or JUnit XML UI test report",
    )
    parser.add_argument(
        "--console-report",
        default=None,
        help="JSON response body exported from GET /v1/console/reports",
    )
    parser.add_argument(
        "--user-study-decisions",
        default=None,
        help="JSONL file from backend export_decisions with paired NFR-11 records",
    )
    parser.add_argument("--json-out", default=None, help="Write system evaluation JSON to file")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit with status 1 if any System NFR row fails",
    )
    return parser
