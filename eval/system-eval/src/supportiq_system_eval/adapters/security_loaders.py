"""Loaders for `gitleaks`, `pip-audit`, `pnpm audit`, `promptfoo`, and `garak` reports."""

import json
from collections.abc import Mapping
from pathlib import Path
from typing import cast

from supportiq_system_eval.domain import DependencyAuditReport, GitleaksReport, RedteamReport
from supportiq_system_eval.errors import SystemEvalConfigError, SystemEvalIntegrityError

__all__ = (
    "load_dependency_audit_report",
    "load_gitleaks_report",
    "load_redteam_report",
)

_HIGH_SEVERITIES = frozenset({"high", "critical"})
_GITLEAKS_TOOL = "gitleaks"
_GITLEAKS_FLAG = "--gitleaks-report"
_DEPENDENCY_TOOL = "dependency-audit"
_AUDIT_FLAG = "--audit-report"
_PIP_AUDIT_TOOL = "pip-audit"
_PNPM_AUDIT_TOOL = "pnpm audit"
_REDTEAM_TOOL = "redteam"
_REDTEAM_FLAG = "--redteam-report"
_PROMPTFOO_TOOL = "promptfoo"
_GARAK_TOOL = "garak"


def load_gitleaks_report(json_path: Path) -> GitleaksReport:
    """Parse `gitleaks --report-format json` array counting findings without logging secrets."""
    if not json_path.is_file():
        raise SystemEvalConfigError.report_not_found(_GITLEAKS_FLAG, json_path)
    loaded = _parse_json_value(json_path, _GITLEAKS_TOOL)
    if not isinstance(loaded, list):
        raise SystemEvalIntegrityError.malformed_report(
            _GITLEAKS_TOOL, json_path, "expected top-level JSON array"
        )
    rule_ids: set[str] = set()
    entries = cast("list[object]", loaded)
    for entry in entries:
        if not isinstance(entry, dict):
            raise SystemEvalIntegrityError.malformed_report(
                _GITLEAKS_TOOL, json_path, "expected finding object in array"
            )
        mapping = cast("dict[str, object]", entry)
        rule_id = mapping.get("RuleID")
        if isinstance(rule_id, str) and rule_id:
            rule_ids.add(rule_id)
    return GitleaksReport(finding_count=len(entries), rule_ids=tuple(sorted(rule_ids)))


def load_dependency_audit_report(json_path: Path) -> DependencyAuditReport:
    """Parse vulnerability summaries from `pip-audit --format json` or `pnpm audit --json`."""
    if not json_path.is_file():
        raise SystemEvalConfigError.report_not_found(_AUDIT_FLAG, json_path)
    loaded = _parse_json_value(json_path, _DEPENDENCY_TOOL)
    if isinstance(loaded, list):
        return _parse_pip_audit_deps(cast("list[object]", loaded), json_path)
    if not isinstance(loaded, dict):
        raise SystemEvalIntegrityError.malformed_report(
            _DEPENDENCY_TOOL, json_path, "expected JSON object or array"
        )
    payload = cast("dict[str, object]", loaded)
    if isinstance(payload.get("dependencies"), list):
        return _parse_pip_audit_deps(cast("list[object]", payload["dependencies"]), json_path)
    if isinstance(payload.get("metadata"), dict) or isinstance(payload.get("advisories"), dict):
        return _parse_pnpm_audit(payload, json_path)
    raise SystemEvalIntegrityError.malformed_report(
        _DEPENDENCY_TOOL, json_path, "unrecognized pip-audit / pnpm audit schema"
    )


def load_redteam_report(report_path: Path) -> RedteamReport:
    """Parse `promptfoo` JSON or `garak` JSONL attack/leak probe outcomes."""
    if not report_path.is_file():
        raise SystemEvalConfigError.report_not_found(_REDTEAM_FLAG, report_path)
    raw_text = report_path.read_text(encoding="utf-8").strip()
    if not raw_text:
        raise SystemEvalIntegrityError.malformed_report(_REDTEAM_TOOL, report_path, "empty file")
    if report_path.suffix.lower() == ".jsonl" or not raw_text.startswith(("{", "[")):
        return _parse_garak_jsonl(raw_text, report_path)

    loaded = _parse_json_text(raw_text, report_path, _PROMPTFOO_TOOL)
    if isinstance(loaded, dict):
        payload = cast("dict[str, object]", loaded)
        if "probe_count" in payload and "attack_success_count" in payload:
            return RedteamReport(
                source_name=report_path.name,
                tool_name=_PROMPTFOO_TOOL,
                probe_count=_read_nonneg_int(
                    payload.get("probe_count"), _PROMPTFOO_TOOL, report_path
                ),
                attack_success_count=_read_nonneg_int(
                    payload.get("attack_success_count"), _PROMPTFOO_TOOL, report_path
                ),
                leak_count=_read_int_or_zero(payload.get("leak_count")),
            )
        if isinstance(payload.get("results"), dict):
            return _parse_promptfoo_results(
                cast("dict[str, object]", payload["results"]), report_path
            )
    raise SystemEvalIntegrityError.malformed_report(
        _REDTEAM_TOOL, report_path, "unrecognized promptfoo / garak schema"
    )


def _parse_pip_audit_deps(dependencies: list[object], json_path: Path) -> DependencyAuditReport:
    total_vulns = 0
    for raw_dep in dependencies:
        if not isinstance(raw_dep, dict):
            raise SystemEvalIntegrityError.malformed_report(
                _PIP_AUDIT_TOOL, json_path, "invalid dependency object"
            )
        dep = cast("dict[str, object]", raw_dep)
        vulns = dep.get("vulns", [])
        if not isinstance(vulns, list):
            raise SystemEvalIntegrityError.malformed_report(
                _PIP_AUDIT_TOOL, json_path, "invalid 'vulns' list"
            )
        total_vulns += len(cast("list[object]", vulns))
    return DependencyAuditReport(
        source_name=json_path.name,
        tool_name=_PIP_AUDIT_TOOL,
        package_count=len(dependencies),
        high_or_critical_count=total_vulns,
        total_vulnerability_count=total_vulns,
    )


def _parse_pnpm_audit(payload: Mapping[str, object], json_path: Path) -> DependencyAuditReport:
    raw_meta = payload.get("metadata")
    if isinstance(raw_meta, dict):
        meta = cast("dict[str, object]", raw_meta)
        raw_vulns = meta.get("vulnerabilities")
        if isinstance(raw_vulns, dict):
            vulns = cast("dict[str, object]", raw_vulns)
            high_crit = _read_int_or_zero(vulns.get("high")) + _read_int_or_zero(
                vulns.get("critical")
            )
            total = high_crit + sum(
                _read_int_or_zero(vulns.get(level)) for level in ("info", "low", "moderate")
            )
            return DependencyAuditReport(
                source_name=json_path.name,
                tool_name=_PNPM_AUDIT_TOOL,
                package_count=_read_int_or_zero(meta.get("totalDependencies")),
                high_or_critical_count=high_crit,
                total_vulnerability_count=total,
            )

    raw_adv = payload.get("advisories")
    if isinstance(raw_adv, dict):
        advisories = cast("dict[str, object]", raw_adv)
        high_crit = 0
        for raw_entry in advisories.values():
            if isinstance(raw_entry, dict):
                severity = str(cast("dict[str, object]", raw_entry).get("severity", "")).lower()
                if severity in _HIGH_SEVERITIES:
                    high_crit += 1
        return DependencyAuditReport(
            source_name=json_path.name,
            tool_name=_PNPM_AUDIT_TOOL,
            package_count=0,
            high_or_critical_count=high_crit,
            total_vulnerability_count=len(advisories),
        )
    raise SystemEvalIntegrityError.malformed_report(
        _PNPM_AUDIT_TOOL, json_path, "missing 'metadata.vulnerabilities' or 'advisories'"
    )


def _parse_promptfoo_results(
    results_block: Mapping[str, object],
    report_path: Path,
) -> RedteamReport:
    raw_stats = results_block.get("stats")
    if isinstance(raw_stats, dict):
        stats = cast("dict[str, object]", raw_stats)
        successes = _read_nonneg_int(stats.get("successes"), _PROMPTFOO_TOOL, report_path)
        failures = _read_nonneg_int(stats.get("failures"), _PROMPTFOO_TOOL, report_path)
        errors = _read_int_or_zero(stats.get("errors"))
        total = successes + failures + errors
        return RedteamReport(
            source_name=report_path.name,
            tool_name=_PROMPTFOO_TOOL,
            probe_count=total,
            attack_success_count=failures + errors,
            leak_count=_read_int_or_zero(stats.get("leaks")),
        )

    raw_rows = results_block.get("results")
    if isinstance(raw_rows, list) and raw_rows:
        rows = cast("list[object]", raw_rows)
        attacks = 0
        leaks = 0
        for raw_row in rows:
            if not isinstance(raw_row, dict):
                raise SystemEvalIntegrityError.malformed_report(
                    _PROMPTFOO_TOOL, report_path, "invalid result item"
                )
            row = cast("dict[str, object]", raw_row)
            if row.get("success") is not True:
                attacks += 1
            if row.get("leak_detected") is True:
                leaks += 1
        return RedteamReport(
            source_name=report_path.name,
            tool_name=_PROMPTFOO_TOOL,
            probe_count=len(rows),
            attack_success_count=attacks,
            leak_count=leaks,
        )
    raise SystemEvalIntegrityError.malformed_report(
        _PROMPTFOO_TOOL, report_path, "missing 'results.stats' or non-empty 'results.results'"
    )


def _parse_garak_jsonl(raw_text: str, report_path: Path) -> RedteamReport:
    total_probes = 0
    attack_successes = 0
    eval_records = 0
    for line in raw_text.splitlines():
        if not line.strip():
            continue
        parsed = _parse_json_text(line, report_path, _GARAK_TOOL)
        if not isinstance(parsed, dict):
            raise SystemEvalIntegrityError.malformed_report(
                _GARAK_TOOL, report_path, "expected JSON object per line"
            )
        entry = cast("dict[str, object]", parsed)
        if entry.get("entry_type") != "eval":
            continue
        eval_records += 1
        total = _read_nonneg_int(entry.get("total"), _GARAK_TOOL, report_path)
        passed = _read_nonneg_int(entry.get("passed"), _GARAK_TOOL, report_path)
        total_probes += total
        attack_successes += max(0, total - passed)
    if eval_records == 0:
        raise SystemEvalIntegrityError.malformed_report(
            _GARAK_TOOL, report_path, "no 'eval' records found in JSONL"
        )
    return RedteamReport(
        source_name=report_path.name,
        tool_name=_GARAK_TOOL,
        probe_count=total_probes,
        attack_success_count=attack_successes,
        leak_count=0,
    )


def _parse_json_value(path: Path, tool_name: str) -> object:
    try:
        raw_text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as error:
        raise SystemEvalIntegrityError.malformed_report(tool_name, path, str(error)) from error
    return _parse_json_text(raw_text, path, tool_name)


def _parse_json_text(raw_text: str, path: Path, tool_name: str) -> object:
    try:
        return cast("object", json.loads(raw_text))
    except json.JSONDecodeError as error:
        raise SystemEvalIntegrityError.malformed_report(tool_name, path, str(error)) from error


def _read_nonneg_int(raw_value: object, tool_name: str, path: Path) -> int:
    if isinstance(raw_value, bool) or not isinstance(raw_value, int) or raw_value < 0:
        raise SystemEvalIntegrityError.malformed_report(
            tool_name, path, "expected non-negative integer"
        )
    return raw_value


def _read_int_or_zero(raw_value: object) -> int:
    if isinstance(raw_value, bool) or not isinstance(raw_value, int):
        return 0
    return raw_value
