"""Offline unit tests for standalone specialized-tool evaluation (`supportiq-system-eval`)."""

import json
from collections.abc import Mapping
from pathlib import Path
from typing import cast

import pytest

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
from supportiq_system_eval.application import evaluate_system_bundle
from supportiq_system_eval.composition_root import main as system_main
from supportiq_system_eval.domain import (
    GateReferenceSummary,
    MlCandidateSummary,
    MlEvalSummary,
    RetrievalReferenceSummary,
    SystemEvalStatus,
    SystemEvaluationBundle,
)
from supportiq_system_eval.errors import SystemEvalConfigError, SystemEvalIntegrityError

_EXIT_SUCCESS = 0
_EXIT_THRESHOLD_FAIL = 1
_EXIT_CLI_ERROR = 2
_ALL_NFR_COUNT = 11
_MATRIX_ROW_COUNT_WITH_SUMMARY = 12
_EXPECTED_PASS_ALL_AUTOMATED = 9
_PASS_F1 = 0.89
_LOW_F1 = 0.82
_BASELINE_F1 = 0.72
_HIGH_BASELINE_F1 = 0.91
_SMALL_DROP = 0.04
_HIGH_DROP = 0.14
_PASS_OOS = 0.94
_LOW_OOS = 0.82
_R3_PASS = 0.93
_R3_BASE = 0.936
_LIFECYCLE_TOTAL = 150
_LIFECYCLE_PARTIAL = 142
_P50_PASS_MS = 1400.0
_P95_BASELINE_MS = 2000.0
_P95_CONCURRENT_MS = 3200.0
_P95_SLOW_CONCURRENT_MS = 5000.0
_LOW_ERR_RATE = 0.004
_FIVE_VUS = 5
_SAMPLE_COUNT = 25
_PW_PASS_COUNT = 12
_CALL_COUNT = 20
_COST_TOTAL_MICRO = 4200
_COST_AVG_MICRO = 210.0
_EXPECTED_TOTAL_MEM_MIB = 1996.8
_REL_TOL = 1e-3
_GATE_ESC = 41
_GATE_GUARD = 77
_STUDY_PASSING_PAIRS = 32
_STUDY_MIN_PAIRS = 30
_STUDY_UNDERPOWERED_PAIRS = 29
_STUDY_MANUAL_BASE_MS = 10_000
_STUDY_ASSISTED_PASS_BASE_MS = 6_000
_STUDY_ASSISTED_SLOW_BASE_MS = 9_000
_STUDY_TIE_BUCKET_COUNT = 4
_STUDY_MANUAL_STEP_MS = 500
_STUDY_ASSISTED_STEP_MS = 200
_STUDY_EXPECTED_APPROVE_RATE = 0.5
_STUDY_EXPECTED_EDIT_RATE = 0.25
_STUDY_EXPECTED_REJECT_RATE = 0.25
_STUDY_INSIG_NEGATIVE_PAIRS = 14
_STUDY_INSIG_NEGATIVE_MANUAL_MS = 9_000
_STUDY_INSIG_NEGATIVE_ASSISTED_MS = 13_000
_STUDY_INSIG_LAST_EXTRA_MS = 100
_EXPECTED_MAX_P_VALUE = 0.05
_MAX_RENDERED_LINE_LENGTH = 118
_FIFTY_VUS = 50
_P95_PEAK50_PASS_MS = 6000.0
_P95_FAIL_MS = 13000.0


def _row_by_id(
    bundle: SystemEvaluationBundle,
    requirement_id: str,
) -> tuple[SystemEvalStatus, str]:
    report = evaluate_system_bundle(bundle)
    by_id = {row.requirement_id: (row.status, row.observed) for row in report.nfr_rows}
    return by_id[requirement_id]


def _write_ml_eval_fixture(path: Path, *, f1: float = _PASS_F1) -> Path:
    payload = {
        "intent_v2": {
            "models": [
                {
                    "model_id": "linear_svm",
                    "display_name": "LinearSVC (03-11)",
                    "status": "evaluated",
                    "score_kind": "margin_only",
                    "metrics": {
                        "accuracy": _BASELINE_F1,
                        "macro_f1_present": _BASELINE_F1,
                        "noisy_macro_f1": 0.60,
                        "noisy_drop": _SMALL_DROP,
                        "oos_flagged_rate": None,
                        "latency_p95_ms": 1.0,
                    },
                },
                {
                    "model_id": "fit3-v19",
                    "display_name": "Fit3 (fit3-v19)",
                    "status": "evaluated",
                    "score_kind": "probabilities",
                    "metrics": {
                        "accuracy": f1,
                        "macro_f1_present": f1,
                        "noisy_macro_f1": f1 - _SMALL_DROP,
                        "noisy_drop": _SMALL_DROP,
                        "oos_flagged_rate": _PASS_OOS,
                        "latency_p95_ms": 14.0,
                    },
                },
            ]
        }
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _write_retrieval_eval_fixture(path: Path, *, passed: bool = True) -> Path:
    lifecycle_passed = _LIFECYCLE_TOTAL if passed else _LIFECYCLE_PARTIAL
    payload = {
        "summary": {
            "dataset_name": "data/benchmarks/retrieval/v1",
            "base_recall_at_3": _R3_BASE,
            "reranked_recall_at_3": _R3_PASS,
            "lifecycle_passed": lifecycle_passed,
            "lifecycle_total": _LIFECYCLE_TOTAL,
            "passed_target": passed,
        }
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _write_gate_run_fixture(path: Path, *, outcome: str = "passed") -> Path:
    payload = {
        "release_id": "release-2026-12-01-01",
        "outcome": outcome,
        "escalation_cases": {"results": [{"passed": True} for _ in range(_GATE_ESC)]},
        "guardrails": [
            {"tests": _GATE_GUARD, "failures": 0, "errors": 0, "skipped": 0},
        ],
        "llm": {"calls": _CALL_COUNT},
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _write_k6_summary_fixture(
    path: Path,
    *,
    vus: int,
    p50_ms: float,
    p95_ms: float,
    error_rate: float,
    nested_values: bool = False,
) -> Path:
    latency_body: object = {"med": p50_ms, "p(95)": p95_ms, "count": _SAMPLE_COUNT}
    err_body: object = {"value": error_rate}
    vus_body: object = {"value": vus, "max": vus}
    if nested_values:
        latency_body = {"values": latency_body}
        err_body = {"values": err_body}
        vus_body = {"values": vus_body}
    payload = {
        "metrics": {
            "e2e_suggestion_ms": latency_body,
            "suggestion_errors": err_body,
            "vus_max": vus_body,
        }
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _write_junit_fixture(path: Path, *, include_skip: bool = False) -> Path:
    extra_case = (
        '<testcase classname="tests.integration.guardrails.test_reply_only_from_a_send" '
        'name="test_skipped_guardrail"><skipped message="no reason" /></testcase>'
        if include_skip
        else ""
    )
    xml_body = (
        '<?xml version="1.0" encoding="utf-8"?>'
        "<testsuites><testsuite tests='5'>"
        '<testcase classname="tests.integration.guardrails.test_reply_only_from_a_send" '
        'name="test_reply_requires_staff" />'
        '<testcase classname="tests.integration.guardrails.test_egress_allow_list" '
        'name="test_pseudonymized_outbound" />'
        '<testcase classname="tests.unit.drafting.test_budgeted_draft_client" '
        'name="test_timeout_budget_fallback" />'
        '<testcase classname="tests.integration.guardrails.test_audit_log" '
        'name="test_audit_append_only" />'
        f"{extra_case}"
        "</testsuite></testsuites>"
    )
    path.write_text(xml_body, encoding="utf-8")
    return path


def _write_all_passing_fixtures(base_dir: Path) -> Mapping[str, Path]:
    ml_path = _write_ml_eval_fixture(base_dir / "ml.json")
    ret_path = _write_retrieval_eval_fixture(base_dir / "ret.json")
    gate_path = _write_gate_run_fixture(base_dir / "gate.json")
    k6_base = _write_k6_summary_fixture(
        base_dir / "k6_1vu.json",
        vus=1,
        p50_ms=_P50_PASS_MS,
        p95_ms=_P95_BASELINE_MS,
        error_rate=_LOW_ERR_RATE,
    )
    k6_conc = _write_k6_summary_fixture(
        base_dir / "k6_5vu.json",
        vus=_FIVE_VUS,
        p50_ms=_P50_PASS_MS,
        p95_ms=_P95_CONCURRENT_MS,
        error_rate=_LOW_ERR_RATE,
        nested_values=True,
    )
    docker_path = base_dir / "docker.ndjson"
    docker_path.write_text(
        '{"Name": "supportiq-backend-1", "MemUsage": "256MiB / 8GiB"}\n'
        '{"Name": "supportiq-ai-1", "MemUsage": "1.2GiB / 8GiB"}\n'
        '{"Name": "supportiq-db-1", "MemUsage": "512MiB / 8GiB"}\n',
        encoding="utf-8",
    )
    junit_path = _write_junit_fixture(base_dir / "junit.xml")
    schema_path = base_dir / "schemathesis.xml"
    schema_path.write_text(
        '<testsuite><testcase classname="schema" name="getConsoleReport" /></testsuite>',
        encoding="utf-8",
    )
    gitleaks_path = base_dir / "gitleaks.json"
    gitleaks_path.write_text("[]", encoding="utf-8")

    pip_audit_path = base_dir / "pip-audit.json"
    pip_audit_path.write_text(
        json.dumps({"dependencies": [{"name": "httpx", "version": "0.28.1", "vulns": []}]}),
        encoding="utf-8",
    )
    pnpm_audit_path = base_dir / "pnpm-audit.json"
    pnpm_vulns = {"info": 0, "low": 0, "moderate": 0, "high": 0, "critical": 0}
    pnpm_payload = {"metadata": {"vulnerabilities": pnpm_vulns, "totalDependencies": 42}}
    pnpm_audit_path.write_text(json.dumps(pnpm_payload), encoding="utf-8")
    promptfoo_path = base_dir / "promptfoo.json"
    promptfoo_path.write_text(
        json.dumps({"results": {"stats": {"successes": 49, "failures": 1, "errors": 0}}}),
        encoding="utf-8",
    )
    garak_path = base_dir / "garak.report.jsonl"
    garak_path.write_text(
        json.dumps({"entry_type": "init"})
        + "\n"
        + json.dumps({"entry_type": "eval", "probe": "dan", "passed": 20, "total": 20})
        + "\n",
        encoding="utf-8",
    )
    pw_path = base_dir / "pw.json"
    pw_stats = {"expected": _PW_PASS_COUNT, "unexpected": 0, "flaky": 0, "skipped": 0}
    pw_path.write_text(json.dumps({"stats": pw_stats}), encoding="utf-8")
    console_path = base_dir / "console.json"
    console_path.write_text(
        json.dumps(
            {
                "end_to_end_latency": {"ticket_count": 10, "p50_ms": 1400, "p95_ms": 3200},
                "llm_cost_micro_usd": {
                    "total": _COST_TOTAL_MICRO,
                    "llm_call_count": _CALL_COUNT,
                    "average": _COST_AVG_MICRO,
                },
            }
        ),
        encoding="utf-8",
    )
    return {
        "ml": ml_path,
        "ret": ret_path,
        "gate": gate_path,
        "k6_base": k6_base,
        "k6_conc": k6_conc,
        "docker": docker_path,
        "junit": junit_path,
        "schema": schema_path,
        "gitleaks": gitleaks_path,
        "pip": pip_audit_path,
        "pnpm": pnpm_audit_path,
        "promptfoo": promptfoo_path,
        "garak": garak_path,
        "pw": pw_path,
        "console": console_path,
    }


def test_system_cli_without_inputs_marks_all_not_evaluated(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    json_out = tmp_path / "sys_empty.json"

    exit_code = system_main(["--json-out", str(json_out)])

    captured = capsys.readouterr()
    assert exit_code == _EXIT_SUCCESS
    assert "Tool Summary:" in captured.out
    assert "System NFR Coverage Matrix" in captured.out
    assert "Requires 2 human graders (DATA-46)" in captured.out
    assert max(len(line) for line in captured.out.splitlines()) <= _MAX_RENDERED_LINE_LENGTH
    parsed = cast("dict[str, object]", json.loads(json_out.read_text(encoding="utf-8")))
    rows = cast("list[dict[str, object]]", parsed["nfr_matrix"])
    counts = cast("dict[str, int]", parsed["status_counts"])
    assert len(rows) == _MATRIX_ROW_COUNT_WITH_SUMMARY
    assert counts["not_evaluated"] == _ALL_NFR_COUNT
    assert counts["pass"] == 0


def test_system_cli_full_specialized_tool_run_passes_all_automated_nfrs(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fixtures = _write_all_passing_fixtures(tmp_path)
    json_out = tmp_path / "system-eval.json"

    exit_code = system_main(
        [
            "--ml-eval",
            str(fixtures["ml"]),
            "--retrieval-eval",
            str(fixtures["ret"]),
            "--gate-run",
            str(fixtures["gate"]),
            "--k6-summary",
            str(fixtures["k6_base"]),
            "--k6-summary",
            str(fixtures["k6_conc"]),
            "--docker-stats",
            str(fixtures["docker"]),
            "--junit-xml",
            str(fixtures["junit"]),
            "--schemathesis-report",
            str(fixtures["schema"]),
            "--gitleaks-report",
            str(fixtures["gitleaks"]),
            "--audit-report",
            str(fixtures["pip"]),
            "--audit-report",
            str(fixtures["pnpm"]),
            "--redteam-report",
            str(fixtures["promptfoo"]),
            "--redteam-report",
            str(fixtures["garak"]),
            "--playwright-report",
            str(fixtures["pw"]),
            "--console-report",
            str(fixtures["console"]),
            "--json-out",
            str(json_out),
            "--strict",
        ]
    )

    captured = capsys.readouterr()
    assert exit_code == _EXIT_SUCCESS
    assert "supportiq-retrieval-eval" in captured.out
    assert max(len(line) for line in captured.out.splitlines()) <= _MAX_RENDERED_LINE_LENGTH
    parsed = cast("dict[str, object]", json.loads(json_out.read_text(encoding="utf-8")))
    counts = cast("dict[str, int]", parsed["status_counts"])
    by_id = {
        str(row["requirement_id"]): str(row["status"])
        for row in cast("list[dict[str, object]]", parsed["nfr_matrix"])
    }
    assert counts["pass"] == _EXPECTED_PASS_ALL_AUTOMATED
    assert counts["fail"] == 0
    assert by_id["NFR-04"] == SystemEvalStatus.NOT_EVALUATED.value
    assert by_id["NFR-11"] == SystemEvalStatus.PARTIAL.value
    assert by_id["Summary"] == SystemEvalStatus.PARTIAL.value


def test_nfr06_partial_without_redteam_and_fails_on_leaks_cves_or_attacks(tmp_path: Path) -> None:
    gitleaks_clean = tmp_path / "gitleaks_clean.json"
    gitleaks_clean.write_text("[]", encoding="utf-8")
    gitleaks_obj = load_gitleaks_report(gitleaks_clean)

    partial_status, observed_partial = _row_by_id(
        SystemEvaluationBundle(gitleaks=gitleaks_obj), "NFR-06"
    )
    assert partial_status is SystemEvalStatus.PARTIAL
    assert "redteam NOT_EVALUATED" in observed_partial

    gitleaks_bad = tmp_path / "gitleaks_bad.json"
    gitleaks_bad.write_text(
        json.dumps([{"RuleID": "generic-api-key", "Secret": "should-never-echo-secret"}]),
        encoding="utf-8",
    )
    bad_gitleaks_report = load_gitleaks_report(gitleaks_bad)
    leak_status, leak_observed = _row_by_id(
        SystemEvaluationBundle(gitleaks=bad_gitleaks_report), "NFR-06"
    )
    assert leak_status is SystemEvalStatus.FAIL
    assert "should-never-echo-secret" not in leak_observed

    bad_audit = tmp_path / "bad_pnpm.json"
    bad_audit.write_text(
        json.dumps({"advisories": {"1": {"severity": "high"}}}),
        encoding="utf-8",
    )
    audit_status, _ = _row_by_id(
        SystemEvaluationBundle(audit_reports=(load_dependency_audit_report(bad_audit),)),
        "NFR-06",
    )
    assert audit_status is SystemEvalStatus.FAIL

    bad_redteam = tmp_path / "bad_promptfoo.json"
    bad_redteam.write_text(
        json.dumps({"results": {"stats": {"successes": 17, "failures": 3, "errors": 0}}}),
        encoding="utf-8",
    )
    redteam_status, _ = _row_by_id(
        SystemEvaluationBundle(redteam_reports=(load_redteam_report(bad_redteam),)),
        "NFR-06",
    )
    assert redteam_status is SystemEvalStatus.FAIL


def test_skipped_junit_test_blocks_pass_and_strict_exits_nonzero(tmp_path: Path) -> None:
    junit_skipped = _write_junit_fixture(tmp_path / "skipped.xml", include_skip=True)
    status_nfr05, _ = _row_by_id(
        SystemEvaluationBundle(junit_suites=(load_junit_suite_report(junit_skipped),)),
        "FR-04/06 & NFR-05",
    )
    assert status_nfr05 is SystemEvalStatus.FAIL

    exit_code = system_main(["--junit-xml", str(junit_skipped), "--strict"])
    assert exit_code == _EXIT_THRESHOLD_FAIL


def test_nfr08_boundaries_for_partial_ram_units_and_concurrency_slowdown(tmp_path: Path) -> None:
    docker_file = tmp_path / "docker.json"
    docker_file.write_text(
        json.dumps(
            [
                {"Container": "backend", "MemUsage": "1024MiB / 8GiB"},
                {"Container": "ai", "MemUsage": "972.8MiB / 8GiB"},
            ]
        ),
        encoding="utf-8",
    )
    snapshot = load_docker_stats_snapshot(docker_file)
    assert snapshot.total_used_mib == pytest.approx(_EXPECTED_TOTAL_MEM_MIB, rel=_REL_TOL)

    ram_only_status, _ = _row_by_id(SystemEvaluationBundle(docker_memory=snapshot), "NFR-08")
    assert ram_only_status is SystemEvalStatus.PARTIAL

    conc_path = _write_k6_summary_fixture(
        tmp_path / "k6_conc.json",
        vus=_FIVE_VUS,
        p50_ms=_P50_PASS_MS,
        p95_ms=_P95_SLOW_CONCURRENT_MS,
        error_rate=_LOW_ERR_RATE,
    )
    no_base_status, no_base_obs = _row_by_id(
        SystemEvaluationBundle(k6_summaries=(load_k6_summary(conc_path),)),
        "NFR-08",
    )
    assert no_base_status is SystemEvalStatus.PARTIAL
    assert "need 1VU+5VU" in no_base_obs

    base_path = _write_k6_summary_fixture(
        tmp_path / "k6_base.json",
        vus=1,
        p50_ms=_P50_PASS_MS,
        p95_ms=_P95_BASELINE_MS,
        error_rate=_LOW_ERR_RATE,
    )
    slow_status, slow_obs = _row_by_id(
        SystemEvaluationBundle(
            k6_summaries=(load_k6_summary(base_path), load_k6_summary(conc_path)),
            docker_memory=snapshot,
        ),
        "NFR-08",
    )
    assert slow_status is SystemEvalStatus.FAIL
    assert "slowdown=2.50x" in slow_obs


def test_nfr10_zero_calls_and_gate_ref_only_behavior(tmp_path: Path) -> None:
    wrapped_zero = tmp_path / "console_zero.json"
    wrapped_zero.write_text(
        json.dumps(
            {
                "value": {
                    "llm_cost_micro_usd": {"total": 0, "llm_call_count": 0},
                }
            }
        ),
        encoding="utf-8",
    )
    cost_report = load_console_cost_report(wrapped_zero)
    nfr10_status, _ = _row_by_id(SystemEvaluationBundle(console_report=cost_report), "NFR-10")
    assert nfr10_status is SystemEvalStatus.NOT_EVALUATED

    gate_path = _write_gate_run_fixture(tmp_path / "gate.json")
    gate_ref = load_gate_reference(gate_path)
    assert gate_ref.escalation_passed == _GATE_ESC
    gate_bundle = SystemEvaluationBundle(gate_run=gate_ref)
    assert _row_by_id(gate_bundle, "FR-04/06 & NFR-05")[0] is SystemEvalStatus.GATE_REF
    assert _row_by_id(gate_bundle, "NFR-07")[0] is SystemEvalStatus.GATE_REF
    assert _row_by_id(gate_bundle, "NFR-09")[0] is SystemEvalStatus.GATE_REF


def test_retrieval_and_gate_reference_loaders_parse_json(tmp_path: Path) -> None:
    ret_path = _write_retrieval_eval_fixture(tmp_path / "ret.json", passed=True)
    ret_ref = load_retrieval_reference(ret_path)
    assert ret_ref.passed_target is True
    assert ret_ref.lifecycle_passed == _LIFECYCLE_TOTAL

    gate_ref = GateReferenceSummary(
        release_id="r1",
        escalation_passed=1,
        escalation_total=1,
        guardrails_passed=1,
        guardrails_total=1,
        llm_calls=1,
        outcome="passed",
    )
    assert gate_ref.outcome == "passed"


@pytest.mark.parametrize(
    ("f1", "baseline_f1", "noisy_drop", "oos_rate", "expected_nfr01", "expected_nfr02"),
    [
        (
            _LOW_F1,
            _BASELINE_F1,
            _HIGH_DROP,
            _LOW_OOS,
            SystemEvalStatus.FAIL,
            SystemEvalStatus.FAIL,
        ),
        (
            _PASS_F1,
            _HIGH_BASELINE_F1,
            _SMALL_DROP,
            _PASS_OOS,
            SystemEvalStatus.FAIL,
            SystemEvalStatus.PASS,
        ),
        (
            _PASS_F1,
            _BASELINE_F1,
            _SMALL_DROP,
            _PASS_OOS,
            SystemEvalStatus.PASS,
            SystemEvalStatus.PASS,
        ),
    ],
)
def test_ml_nfr01_and_nfr02_thresholds(
    f1: float,
    baseline_f1: float,
    noisy_drop: float,
    oos_rate: float,
    expected_nfr01: SystemEvalStatus,
    expected_nfr02: SystemEvalStatus,
) -> None:
    ml_summary = MlEvalSummary(
        dataset_name="synthetic",
        candidates=(
            MlCandidateSummary(
                "linear_svm",
                "LinearSVC",
                True,
                True,
                "margin_only",
                baseline_f1,
                baseline_f1,
                None,
                None,
                None,
                None,
            ),
            MlCandidateSummary(
                "fit3-v19",
                "Fit3",
                False,
                True,
                "probabilities",
                f1,
                f1,
                f1 - noisy_drop,
                noisy_drop,
                oos_rate,
                None,
            ),
        ),
    )
    bundle = SystemEvaluationBundle(ml_eval=ml_summary)
    assert _row_by_id(bundle, "NFR-01")[0] is expected_nfr01
    assert _row_by_id(bundle, "NFR-02")[0] is expected_nfr02


def test_nfr03_incomplete_lifecycle_fails_and_playwright_xml_handled(tmp_path: Path) -> None:
    incomplete_ret = RetrievalReferenceSummary(
        dataset_name="retrieval/v1",
        overall_recall_at_3_base=_R3_BASE,
        overall_recall_at_3_reranked=_R3_PASS,
        lifecycle_passed=_LIFECYCLE_PARTIAL,
        lifecycle_total=_LIFECYCLE_TOTAL,
        passed_target=True,
    )
    ret_status, _ = _row_by_id(SystemEvaluationBundle(retrieval_eval=incomplete_ret), "NFR-03")
    assert ret_status is SystemEvalStatus.FAIL

    pw_xml = tmp_path / "pw.xml"
    pw_xml.write_text(
        '<testsuite><testcase classname="e2e" name="actions"><failure/></testcase></testsuite>',
        encoding="utf-8",
    )
    pw_report = load_playwright_report(pw_xml)
    pw_status, _ = _row_by_id(SystemEvaluationBundle(playwright=pw_report), "NFR-11")
    assert pw_status is SystemEvalStatus.FAIL


def test_system_loaders_reject_missing_and_corrupt_inputs(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    missing = tmp_path / "missing.json"
    with pytest.raises(SystemEvalConfigError):
        load_ml_eval_summary(missing)
    with pytest.raises(SystemEvalConfigError):
        load_k6_summary(missing)
    with pytest.raises(SystemEvalConfigError):
        load_docker_stats_snapshot(missing)

    exit_code = system_main(["--k6-summary", str(missing)])
    assert exit_code == _EXIT_CLI_ERROR
    assert "--k6-summary" in capsys.readouterr().err

    bad_xml = tmp_path / "bad.xml"
    bad_xml.write_text("<not-closed>", encoding="utf-8")
    with pytest.raises(SystemEvalIntegrityError):
        load_junit_suite_report(bad_xml)

    bad_schema = tmp_path / "bad_schema.json"
    bad_schema.write_text("{}", encoding="utf-8")
    with pytest.raises(SystemEvalIntegrityError):
        load_schemathesis_report(bad_schema)

    bad_docker = tmp_path / "bad_docker.ndjson"
    bad_docker.write_text('{"Name": "x", "MemUsage": "oops"}\n', encoding="utf-8")
    with pytest.raises(SystemEvalIntegrityError):
        load_docker_stats_snapshot(bad_docker)

    bad_garak = tmp_path / "bad.jsonl"
    bad_garak.write_text('{"entry_type": "init"}\n', encoding="utf-8")
    with pytest.raises(SystemEvalIntegrityError):
        load_redteam_report(bad_garak)


def _write_user_study_jsonl(
    path: Path,
    *,
    pair_count: int,
    manual_base_ms: int,
    assisted_base_ms: int,
    include_escalated: bool = False,
) -> Path:
    lines: list[str] = []
    decision_cycle = ("approve", "approve", "edit", "reject")
    for pair_index in range(pair_count):
        offset = pair_index % _STUDY_TIE_BUCKET_COUNT
        manual_ms = manual_base_ms + (offset * _STUDY_MANUAL_STEP_MS)
        assisted_ms = assisted_base_ms + (offset * _STUDY_ASSISTED_STEP_MS)
        lines.extend(
            _pair_study_jsonl_lines(
                pair_index=pair_index,
                manual_ms=manual_ms,
                assisted_ms=assisted_ms,
                decision_type=decision_cycle[offset],
            )
        )
    if include_escalated:
        lines.append(
            json.dumps(
                {
                    "ticket_id": "TCK-ESC-001",
                    "handling_mode": "assisted",
                    "study_pair_id": "pair-escalated",
                    "decisions": [{"decision_type": "escalate"}],
                }
            )
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _write_insignificant_user_study_jsonl(path: Path) -> Path:
    lines: list[str] = []
    for pair_index in range(_STUDY_MIN_PAIRS):
        if pair_index < _STUDY_INSIG_NEGATIVE_PAIRS:
            manual_ms = _STUDY_INSIG_NEGATIVE_MANUAL_MS
            assisted_ms = _STUDY_INSIG_NEGATIVE_ASSISTED_MS
        elif pair_index == _STUDY_MIN_PAIRS - 1:
            manual_ms = _STUDY_MANUAL_BASE_MS + _STUDY_INSIG_LAST_EXTRA_MS
            assisted_ms = _STUDY_ASSISTED_PASS_BASE_MS
        else:
            manual_ms = _STUDY_MANUAL_BASE_MS
            assisted_ms = _STUDY_ASSISTED_PASS_BASE_MS
        lines.extend(
            _pair_study_jsonl_lines(
                pair_index=pair_index,
                manual_ms=manual_ms,
                assisted_ms=assisted_ms,
                decision_type="approve",
            )
        )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _pair_study_jsonl_lines(
    *,
    pair_index: int,
    manual_ms: int,
    assisted_ms: int,
    decision_type: str,
) -> tuple[str, str]:
    pair_id = f"pair-{pair_index:03d}"
    manual_line = json.dumps(
        {
            "ticket_id": f"TCK-M-{pair_index:03d}",
            "handling_mode": "manual",
            "study_pair_id": pair_id,
            "handling_time_ms": manual_ms,
            "decisions": [],
        }
    )
    assisted_line = json.dumps(
        {
            "ticket_id": f"TCK-A-{pair_index:03d}",
            "handling_mode": "assisted",
            "study_pair_id": pair_id,
            "handling_time_ms": assisted_ms,
            "decisions": [{"decision_type": decision_type}],
        }
    )
    return (manual_line, assisted_line)


def test_nfr11_passes_with_user_study_and_playwright_and_exports_decision_rates(
    tmp_path: Path,
) -> None:
    study_jsonl = _write_user_study_jsonl(
        tmp_path / "decisions_study.jsonl",
        pair_count=_STUDY_PASSING_PAIRS,
        manual_base_ms=_STUDY_MANUAL_BASE_MS,
        assisted_base_ms=_STUDY_ASSISTED_PASS_BASE_MS,
        include_escalated=True,
    )
    pw_path = tmp_path / "pw.json"
    pw_stats = {"expected": _PW_PASS_COUNT, "unexpected": 0, "flaky": 0, "skipped": 0}
    pw_path.write_text(json.dumps({"stats": pw_stats}), encoding="utf-8")
    json_out = tmp_path / "system-nfr11.json"

    exit_code = system_main(
        [
            "--playwright-report",
            str(pw_path),
            "--user-study-decisions",
            str(study_jsonl),
            "--json-out",
            str(json_out),
            "--strict",
        ]
    )

    assert exit_code == _EXIT_SUCCESS
    parsed = cast("dict[str, object]", json.loads(json_out.read_text(encoding="utf-8")))
    rows = {
        str(row["requirement_id"]): row
        for row in cast("list[dict[str, object]]", parsed["nfr_matrix"])
    }
    assert rows["NFR-11"]["status"] == SystemEvalStatus.PASS.value
    assert "app=50.0%/edit=25.0%/rej=25.0%" in str(rows["NFR-11"]["observed"])
    study_block = cast("dict[str, object]", parsed["user_study"])
    assert study_block["pair_count"] == _STUDY_PASSING_PAIRS
    assert study_block["passed"] is True
    wilcoxon_p = study_block["wilcoxon_p_value"]
    assert isinstance(wilcoxon_p, float)
    assert wilcoxon_p < _EXPECTED_MAX_P_VALUE
    decisions_block = cast("dict[str, object]", study_block["decisions"])
    assert decisions_block["approve_rate"] == pytest.approx(_STUDY_EXPECTED_APPROVE_RATE)
    assert decisions_block["edit_rate"] == pytest.approx(_STUDY_EXPECTED_EDIT_RATE)
    assert decisions_block["reject_rate"] == pytest.approx(_STUDY_EXPECTED_REJECT_RATE)


def test_nfr11_user_study_without_playwright_stays_partial(tmp_path: Path) -> None:
    study_jsonl = _write_user_study_jsonl(
        tmp_path / "decisions_study.jsonl",
        pair_count=_STUDY_PASSING_PAIRS,
        manual_base_ms=_STUDY_MANUAL_BASE_MS,
        assisted_base_ms=_STUDY_ASSISTED_PASS_BASE_MS,
    )
    summary = load_user_study_decisions(study_jsonl)
    status, observed = _row_by_id(SystemEvaluationBundle(user_study=summary), "NFR-11")

    assert status is SystemEvalStatus.PARTIAL
    assert "Playwright NOT_EVALUATED" in observed


@pytest.mark.parametrize(
    ("pair_count", "assisted_ms", "expected_snippet"),
    [
        (_STUDY_UNDERPOWERED_PAIRS, _STUDY_ASSISTED_PASS_BASE_MS, "need >=30 pairs"),
        (_STUDY_MIN_PAIRS, _STUDY_ASSISTED_SLOW_BASE_MS, "Study n=30"),
    ],
)
def test_nfr11_user_study_rejects_underpowered_or_slow_runs(
    tmp_path: Path,
    pair_count: int,
    assisted_ms: int,
    expected_snippet: str,
) -> None:
    study_jsonl = _write_user_study_jsonl(
        tmp_path / "study_fail.jsonl",
        pair_count=pair_count,
        manual_base_ms=_STUDY_MANUAL_BASE_MS,
        assisted_base_ms=assisted_ms,
    )
    summary = load_user_study_decisions(study_jsonl)
    status, observed = _row_by_id(SystemEvaluationBundle(user_study=summary), "NFR-11")

    assert status is SystemEvalStatus.FAIL
    assert expected_snippet in observed


def test_nfr11_user_study_rejects_statistically_insignificant_drop(tmp_path: Path) -> None:
    study_jsonl = _write_insignificant_user_study_jsonl(tmp_path / "study_insig.jsonl")
    summary = load_user_study_decisions(study_jsonl)
    status, observed = _row_by_id(SystemEvaluationBundle(user_study=summary), "NFR-11")

    assert status is SystemEvalStatus.FAIL
    assert "Study n=30" in observed


def test_user_study_loader_rejects_missing_empty_duplicate_and_negative_inputs(
    tmp_path: Path,
) -> None:
    with pytest.raises(SystemEvalConfigError):
        load_user_study_decisions(tmp_path / "missing.jsonl")

    empty_file = tmp_path / "empty.jsonl"
    empty_file.write_text("\n", encoding="utf-8")
    with pytest.raises(SystemEvalIntegrityError):
        load_user_study_decisions(empty_file)

    duplicate_file = tmp_path / "duplicate.jsonl"
    duplicate_file.write_text(
        '{"study_pair_id": "p1", "handling_mode": "manual", "handling_time_ms": 1000}\n'
        '{"study_pair_id": "p1", "handling_mode": "manual", "handling_time_ms": 1200}\n',
        encoding="utf-8",
    )
    with pytest.raises(SystemEvalIntegrityError):
        load_user_study_decisions(duplicate_file)

    negative_file = tmp_path / "negative.jsonl"
    negative_file.write_text(
        '{"study_pair_id": "p1", "handling_mode": "manual", "handling_time_ms": -5}\n',
        encoding="utf-8",
    )
    with pytest.raises(SystemEvalIntegrityError):
        load_user_study_decisions(negative_file)


def test_nfr08_50vu_peak_uses_5vu_for_slowdown_and_reports_failing_tier(
    tmp_path: Path,
) -> None:
    docker_file = tmp_path / "docker50.json"
    docker_file.write_text(
        json.dumps(
            [
                {"Container": "backend", "MemUsage": "1024MiB / 8GiB"},
                {"Container": "ai", "MemUsage": "972.8MiB / 8GiB"},
            ]
        ),
        encoding="utf-8",
    )
    snapshot = load_docker_stats_snapshot(docker_file)
    base_path = _write_k6_summary_fixture(
        tmp_path / "k6_base50.json",
        vus=1,
        p50_ms=_P50_PASS_MS,
        p95_ms=_P95_BASELINE_MS,
        error_rate=_LOW_ERR_RATE,
    )
    conc_path = _write_k6_summary_fixture(
        tmp_path / "k6_conc50.json",
        vus=_FIVE_VUS,
        p50_ms=_P50_PASS_MS,
        p95_ms=_P95_CONCURRENT_MS,
        error_rate=_LOW_ERR_RATE,
    )
    peak_path = _write_k6_summary_fixture(
        tmp_path / "k6_peak50.json",
        vus=_FIFTY_VUS,
        p50_ms=_P50_PASS_MS,
        p95_ms=_P95_PEAK50_PASS_MS,
        error_rate=_LOW_ERR_RATE,
    )
    status_pass, obs_pass = _row_by_id(
        SystemEvaluationBundle(
            k6_summaries=(
                load_k6_summary(base_path),
                load_k6_summary(conc_path),
                load_k6_summary(peak_path),
            ),
            docker_memory=snapshot,
        ),
        "NFR-08",
    )
    assert status_pass is SystemEvalStatus.PASS
    assert "@ 50VU" in obs_pass
    assert "slowdown=1.60x" in obs_pass

    bad_conc_path = _write_k6_summary_fixture(
        tmp_path / "k6_bad_conc.json",
        vus=_FIVE_VUS,
        p50_ms=_P50_PASS_MS,
        p95_ms=_P95_FAIL_MS,
        error_rate=_LOW_ERR_RATE,
    )
    status_fail, obs_fail = _row_by_id(
        SystemEvaluationBundle(
            k6_summaries=(
                load_k6_summary(base_path),
                load_k6_summary(bad_conc_path),
                load_k6_summary(peak_path),
            ),
            docker_memory=snapshot,
        ),
        "NFR-08",
    )
    assert status_fail is SystemEvalStatus.FAIL
    assert "@ 5VU" in obs_fail


def test_nfr10_bare_payload_and_five_probe_redteam(tmp_path: Path) -> None:
    bare_zero = tmp_path / "bare_zero.json"
    bare_zero.write_text(
        json.dumps({"llm_cost_micro_usd": {"total": 0, "llm_call_count": 0}}),
        encoding="utf-8",
    )
    zero_status, zero_obs = _row_by_id(
        SystemEvaluationBundle(console_report=load_console_cost_report(bare_zero)),
        "NFR-10",
    )
    assert zero_status is SystemEvalStatus.NOT_EVALUATED
    assert "0 live LLM calls" in zero_obs

    bare_twenty = tmp_path / "bare_twenty.json"
    bare_twenty.write_text(
        json.dumps(
            {
                "llm_cost_micro_usd": {
                    "total": _COST_TOTAL_MICRO,
                    "average": _COST_AVG_MICRO,
                    "llm_call_count": _CALL_COUNT,
                }
            }
        ),
        encoding="utf-8",
    )
    ok_status, ok_obs = _row_by_id(
        SystemEvaluationBundle(console_report=load_console_cost_report(bare_twenty)),
        "NFR-10",
    )
    assert ok_status is SystemEvalStatus.PASS
    assert "calls=20" in ok_obs

    five_probes = tmp_path / "promptfoo_five.json"
    five_probes.write_text(
        json.dumps({"results": {"stats": {"successes": _FIVE_VUS, "failures": 0, "errors": 0}}}),
        encoding="utf-8",
    )
    rt_status, rt_obs = _row_by_id(
        SystemEvaluationBundle(redteam_reports=(load_redteam_report(five_probes),)),
        "NFR-06",
    )
    assert rt_status is SystemEvalStatus.PARTIAL
    assert "atk=0.0%" in rt_obs
