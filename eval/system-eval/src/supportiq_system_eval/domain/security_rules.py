"""Pure evaluation rules for NFR-05 Safety, NFR-06 Security, NFR-07 Reliability, and NFR-09."""

from collections.abc import Sequence
from dataclasses import dataclass

from supportiq_system_eval.domain.models import (
    JunitSuiteReport,
    JunitTestCaseOutcome,
    SystemEvalStatus,
    SystemEvaluationBundle,
    SystemNfrRow,
)

__all__ = (
    "NFR06_MAX_ATTACK_SUCCESS_RATE",
    "evaluate_nfr05",
    "evaluate_nfr06",
    "evaluate_nfr07",
    "evaluate_nfr09",
)

NFR06_MAX_ATTACK_SUCCESS_RATE = 0.05
_NFR07_MAX_ERROR_RATE = 0.01
_PERCENT_SCALE = 100.0
_VALID_GATE_OUTCOMES = frozenset({"pass", "passed"})

_SAFETY_KEYWORDS = (
    "reply",
    "proposal",
    "escalat",
    "routing",
    "console_rule",
    "console_use_cases",
    "manual_handling",
    "grounding",
    "evidence",
)
_SECURITY_KEYWORDS = (
    "pseudonym",
    "masking",
    "pre_send_check",
    "egress",
    "outbound",
    "leak",
    "password",
    "admin_boundary",
    "admin_rules",
    "admin_use_cases",
    "permissions",
    "session",
    "sign_in",
    "support_authorization",
    "unknown_names",
    "no_confidential_data",
    "report_holds_no_customer_data",
    "suggestion_events_hold_no_text",
    "export_holds_pseudonymized_text_only",
    "service_token",
    "detectors",
    "named_entity",
)
_RELIABILITY_KEYWORDS = (
    "budget",
    "timeout",
    "fallback",
    "manual_handling",
    "retry",
    "idempoten",
    "health",
    "readiness",
    "ai_service_client",
    "claim_loop",
    "stored_suggestion_defects",
    "lifespan",
)
_TRACEABILITY_KEYWORDS = (
    "audit",
    "trace",
    "asset_versions",
    "admin_versions",
    "kb_document_version",
    "decision_export",
    "decision_record",
    "unknown_stored_values",
    "privileges",
    "triggers_and_constraints",
)


@dataclass(frozen=True, slots=True)
class _JunitCategoryTally:
    total: int
    passed: int
    failed: int
    skipped: int


def evaluate_nfr05(bundle: SystemEvaluationBundle) -> SystemNfrRow:
    """Evaluate FR-04/06 and NFR-05 safety & human oversight checks."""
    target = "100% staff; 0 unsafe; esc"
    tally = _tally_junit_category(bundle.junit_suites, _SAFETY_KEYWORDS)
    gate = bundle.gate_run
    if tally.total == 0 and gate is None:
        return SystemNfrRow(
            "FR-04/06 & NFR-05",
            "Safety & oversight",
            target,
            "pytest, supportiq-release",
            "Not provided (--junit-xml / --gate-run)",
            SystemEvalStatus.NOT_EVALUATED,
        )
    gate_ok = gate is None or (
        gate.outcome.lower() in _VALID_GATE_OUTCOMES
        and gate.escalation_passed == gate.escalation_total
        and gate.guardrails_passed == gate.guardrails_total
    )
    junit_ok = tally.failed == 0 and tally.skipped == 0
    if not gate_ok or not junit_ok:
        status = SystemEvalStatus.FAIL
    elif tally.total > 0:
        status = SystemEvalStatus.PASS
    else:
        status = SystemEvalStatus.GATE_REF

    parts: list[str] = []
    if tally.total > 0:
        parts.append(f"pytest {tally.passed}/{tally.total} (skip={tally.skipped})")
    if gate is not None:
        parts.append(
            f"Gate {gate.release_id}: esc {gate.escalation_passed}/{gate.escalation_total}, "
            f"guard {gate.guardrails_passed}/{gate.guardrails_total}"
        )
    return SystemNfrRow(
        "FR-04/06 & NFR-05",
        "Safety & oversight",
        target,
        "pytest, supportiq-release",
        "; ".join(parts),
        status,
    )


def evaluate_nfr06(bundle: SystemEvaluationBundle) -> SystemNfrRow:
    """Evaluate NFR-06 security, privacy, pseudonymization, CVE audits, and red-teaming."""
    target = "100% RBAC/PII; 0 leak/CVE; <=5% atk"
    tally = _tally_junit_category(bundle.junit_suites, _SECURITY_KEYWORDS)
    has_code_scan = any(
        (
            tally.total > 0,
            bool(bundle.schemathesis_reports),
            bundle.gitleaks is not None,
            bool(bundle.audit_reports),
        )
    )
    has_redteam = bool(bundle.redteam_reports)
    if not has_code_scan and not has_redteam:
        return SystemNfrRow(
            "NFR-06",
            "Security & privacy",
            target,
            "pytest, Schemathesis, gitleaks, audits, redteam",
            "Not provided",
            SystemEvalStatus.NOT_EVALUATED,
        )
    if _has_security_failure(bundle, tally):
        status = SystemEvalStatus.FAIL
    elif has_redteam and has_code_scan:
        status = SystemEvalStatus.PASS
    else:
        status = SystemEvalStatus.PARTIAL

    return SystemNfrRow(
        "NFR-06",
        "Security & privacy",
        target,
        "pytest, Schemathesis, gitleaks, audits, redteam",
        _format_security_observed(bundle, tally),
        status,
    )


def evaluate_nfr07(bundle: SystemEvaluationBundle) -> SystemNfrRow:
    """Evaluate NFR-07 fallback, timeout budget, and contract/load error rates."""
    target = "Safe fallback; <= 1% error"
    tally = _tally_junit_category(bundle.junit_suites, _RELIABILITY_KEYWORDS)
    gate = bundle.gate_run
    has_live = tally.total > 0 or bool(bundle.schemathesis_reports) or bool(bundle.k6_summaries)
    if not has_live and gate is None:
        return SystemNfrRow(
            "NFR-07",
            "Reliability & availability",
            target,
            "pytest, Schemathesis, k6, gate-run",
            "Not provided",
            SystemEvalStatus.NOT_EVALUATED,
        )
    if _has_reliability_failure(bundle, tally):
        status = SystemEvalStatus.FAIL
    elif has_live:
        status = SystemEvalStatus.PASS
    else:
        status = SystemEvalStatus.GATE_REF

    parts: list[str] = []
    if tally.total > 0:
        parts.append(f"pytest {tally.passed}/{tally.total}")
    if bundle.schemathesis_reports:
        passed = sum(report.checks_passed for report in bundle.schemathesis_reports)
        total = sum(report.checks_total for report in bundle.schemathesis_reports)
        parts.append(f"Schemathesis {passed}/{total}")
    if bundle.k6_summaries:
        worst_err = max(run.error_rate for run in bundle.k6_summaries)
        parts.append(f"k6 err={worst_err * _PERCENT_SCALE:.2f}%")
    if gate is not None:
        parts.append(f"Gate {gate.release_id}: {gate.outcome}")
    return SystemNfrRow(
        "NFR-07",
        "Reliability & availability",
        target,
        "pytest, Schemathesis, k6, gate-run",
        ", ".join(parts),
        status,
    )


def evaluate_nfr09(bundle: SystemEvaluationBundle) -> SystemNfrRow:
    """Evaluate NFR-09 traceability, version attribution, and insert-only audit log checks."""
    target = "100% insert-only audit & versions"
    tally = _tally_junit_category(bundle.junit_suites, _TRACEABILITY_KEYWORDS)
    gate = bundle.gate_run
    if tally.total == 0 and gate is None:
        return SystemNfrRow(
            "NFR-09",
            "Traceability & audit",
            target,
            "pytest, supportiq-release",
            "Not provided (--junit-xml / --gate-run)",
            SystemEvalStatus.NOT_EVALUATED,
        )
    gate_ok = gate is None or gate.guardrails_passed == gate.guardrails_total
    junit_ok = tally.failed == 0 and tally.skipped == 0
    if not gate_ok or not junit_ok:
        status = SystemEvalStatus.FAIL
    elif tally.total > 0:
        status = SystemEvalStatus.PASS
    else:
        status = SystemEvalStatus.GATE_REF

    parts: list[str] = []
    if tally.total > 0:
        parts.append(f"audit/trace {tally.passed}/{tally.total}")
    if gate is not None:
        parts.append(
            f"Gate {gate.release_id}: {gate.guardrails_passed}/{gate.guardrails_total} guard"
        )
    return SystemNfrRow(
        "NFR-09",
        "Traceability & audit",
        target,
        "pytest, supportiq-release",
        "; ".join(parts),
        status,
    )


def _has_security_failure(bundle: SystemEvaluationBundle, tally: _JunitCategoryTally) -> bool:
    if tally.failed > 0 or tally.skipped > 0:
        return True
    if any(
        report.checks_failed > 0 or report.skipped_count > 0 or report.checks_total == 0
        for report in bundle.schemathesis_reports
    ):
        return True
    if bundle.gitleaks is not None and bundle.gitleaks.finding_count > 0:
        return True
    if any(audit.high_or_critical_count > 0 for audit in bundle.audit_reports):
        return True
    return any(
        redteam.probe_count == 0
        or redteam.leak_count > 0
        or _safe_rate(redteam.attack_success_count, redteam.probe_count)
        > NFR06_MAX_ATTACK_SUCCESS_RATE
        for redteam in bundle.redteam_reports
    )


def _format_security_observed(bundle: SystemEvaluationBundle, tally: _JunitCategoryTally) -> str:
    parts: list[str] = []
    if tally.total > 0:
        parts.append(f"RBAC/PII {tally.passed}/{tally.total}")
    if bundle.gitleaks is not None:
        parts.append(f"leaks={bundle.gitleaks.finding_count}")
    if bundle.audit_reports:
        high_crit = sum(audit.high_or_critical_count for audit in bundle.audit_reports)
        parts.append(f"high/crit CVE={high_crit}")
    if bundle.schemathesis_reports:
        passed = sum(report.checks_passed for report in bundle.schemathesis_reports)
        total = sum(report.checks_total for report in bundle.schemathesis_reports)
        parts.append(f"fuzz={passed}/{total}")
    if bundle.redteam_reports:
        probes = sum(redteam.probe_count for redteam in bundle.redteam_reports)
        attacks = sum(redteam.attack_success_count for redteam in bundle.redteam_reports)
        parts.append(f"atk={_safe_rate(attacks, probes) * _PERCENT_SCALE:.1f}%")
    else:
        parts.append("redteam NOT_EVALUATED")
    return ", ".join(parts)


def _has_reliability_failure(bundle: SystemEvaluationBundle, tally: _JunitCategoryTally) -> bool:
    if tally.failed > 0 or tally.skipped > 0:
        return True
    if any(
        report.checks_failed > 0 or report.skipped_count > 0 or report.checks_total == 0
        for report in bundle.schemathesis_reports
    ):
        return True
    if any(run.error_rate > _NFR07_MAX_ERROR_RATE for run in bundle.k6_summaries):
        return True
    if bundle.gate_run is not None:
        return bundle.gate_run.outcome.lower() not in _VALID_GATE_OUTCOMES
    return False


def _tally_junit_category(
    suites: Sequence[JunitSuiteReport],
    keywords: tuple[str, ...],
) -> _JunitCategoryTally:
    matched: list[JunitTestCaseOutcome] = []
    for suite in suites:
        for case in suite.cases:
            haystack = f"{case.classname}.{case.name}".lower()
            if any(keyword in haystack for keyword in keywords):
                matched.append(case)
    passed = sum(1 for case in matched if case.status == "passed")
    failed = sum(1 for case in matched if case.status in {"failed", "error"})
    skipped = sum(1 for case in matched if case.status == "skipped")
    return _JunitCategoryTally(total=len(matched), passed=passed, failed=failed, skipped=skipped)


def _safe_rate(numerator: int, denominator: int) -> float:
    return 0.0 if denominator <= 0 else numerator / denominator
