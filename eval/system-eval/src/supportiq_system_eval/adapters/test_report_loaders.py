"""Loaders for pytest JUnit XML, Schemathesis contract reports, and Playwright E2E."""

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Literal, cast
from xml.parsers import expat

from supportiq_system_eval.domain import (
    JunitSuiteReport,
    JunitTestCaseOutcome,
    PlaywrightReport,
    SchemathesisReport,
)
from supportiq_system_eval.errors import SystemEvalConfigError, SystemEvalIntegrityError

__all__ = (
    "load_junit_suite_report",
    "load_playwright_report",
    "load_schemathesis_report",
)

type _CaseStatus = Literal["passed", "failed", "error", "skipped"]

_PYTEST_TOOL = "pytest"
_PYTEST_FLAG = "--junit-xml"
_SCHEMATHESIS_TOOL = "Schemathesis"
_SCHEMATHESIS_FLAG = "--schemathesis-report"
_PLAYWRIGHT_TOOL = "Playwright"
_PLAYWRIGHT_FLAG = "--playwright-report"


class _JunitXmlCollector:
    """Expat event accumulator parsing JUnit `<testcase>` elements safely without external DTD."""

    def __init__(self) -> None:
        self.cases: list[JunitTestCaseOutcome] = []
        self._in_testcase = False
        self._classname = ""
        self._name = ""
        self._status: _CaseStatus = "passed"

    def handle_start(self, element_name: str, attrs: dict[str, str]) -> None:
        if element_name == "testcase":
            self._in_testcase = True
            self._classname = attrs.get("classname", "")
            self._name = attrs.get("name", "")
            self._status = "passed"
            return
        if not self._in_testcase:
            return
        if element_name == "failure":
            self._status = "failed"
        elif element_name == "error" and self._status != "failed":
            self._status = "error"
        elif element_name == "skipped" and self._status == "passed":
            self._status = "skipped"

    def handle_end(self, element_name: str) -> None:
        if element_name == "testcase" and self._in_testcase:
            self.cases.append(
                JunitTestCaseOutcome(
                    classname=self._classname,
                    name=self._name,
                    status=self._status,
                )
            )
            self._in_testcase = False


def load_junit_suite_report(xml_path: Path) -> JunitSuiteReport:
    """Parse `pytest --junitxml` test cases into immutable domain verdicts."""
    if not xml_path.is_file():
        raise SystemEvalConfigError.report_not_found(_PYTEST_FLAG, xml_path)
    cases = _parse_junit_xml_bytes(xml_path.read_bytes(), xml_path, _PYTEST_TOOL)
    return JunitSuiteReport(source_name=xml_path.name, cases=cases)


def load_schemathesis_report(report_path: Path) -> SchemathesisReport:
    """Parse Schemathesis JUnit XML or JSON fuzzing results."""
    if not report_path.is_file():
        raise SystemEvalConfigError.report_not_found(_SCHEMATHESIS_FLAG, report_path)
    if report_path.suffix.lower() == ".xml":
        cases = _parse_junit_xml_bytes(report_path.read_bytes(), report_path, _SCHEMATHESIS_TOOL)
        failed = sum(1 for case in cases if case.status in {"failed", "error"})
        skipped = sum(1 for case in cases if case.status == "skipped")
        passed = sum(1 for case in cases if case.status == "passed")
        return SchemathesisReport(
            source_name=report_path.name,
            checks_total=len(cases),
            checks_passed=passed,
            checks_failed=failed,
            skipped_count=skipped,
        )

    payload = _load_json_mapping(report_path, _SCHEMATHESIS_TOOL)
    if isinstance(payload.get("results"), list):
        return _parse_schemathesis_results(cast("list[object]", payload["results"]), report_path)
    checks_total = _read_int_default(payload, "checks_total", -1)
    if checks_total >= 0:
        passed = _read_nonneg_int(payload.get("checks_passed"), _SCHEMATHESIS_TOOL, report_path)
        failed = _read_nonneg_int(payload.get("checks_failed"), _SCHEMATHESIS_TOOL, report_path)
        skipped = _read_optional_int(payload.get("skipped")) or 0
        return SchemathesisReport(
            source_name=report_path.name,
            checks_total=checks_total,
            checks_passed=passed,
            checks_failed=failed,
            skipped_count=skipped,
        )
    raise SystemEvalIntegrityError.malformed_report(
        _SCHEMATHESIS_TOOL, report_path, "unsupported JSON structure"
    )


def load_playwright_report(report_path: Path) -> PlaywrightReport:
    """Parse Playwright E2E JSON (`--reporter=json`) or JUnit XML (`--reporter=junit`) report."""
    if not report_path.is_file():
        raise SystemEvalConfigError.report_not_found(_PLAYWRIGHT_FLAG, report_path)
    if report_path.suffix.lower() == ".xml":
        cases = _parse_junit_xml_bytes(report_path.read_bytes(), report_path, _PLAYWRIGHT_TOOL)
        passed = sum(1 for case in cases if case.status == "passed")
        failed = sum(1 for case in cases if case.status in {"failed", "error"})
        skipped = sum(1 for case in cases if case.status == "skipped")
        return PlaywrightReport(
            passed_count=passed,
            failed_count=failed,
            flaky_count=0,
            skipped_count=skipped,
        )

    payload = _load_json_mapping(report_path, _PLAYWRIGHT_TOOL)
    raw_stats = payload.get("stats")
    if not isinstance(raw_stats, dict):
        raise SystemEvalIntegrityError.malformed_report(
            _PLAYWRIGHT_TOOL, report_path, "missing 'stats' object"
        )
    stats = cast("dict[str, object]", raw_stats)
    return PlaywrightReport(
        passed_count=_read_nonneg_int(stats.get("expected"), _PLAYWRIGHT_TOOL, report_path),
        failed_count=_read_nonneg_int(stats.get("unexpected"), _PLAYWRIGHT_TOOL, report_path),
        flaky_count=_read_optional_int(stats.get("flaky")) or 0,
        skipped_count=_read_optional_int(stats.get("skipped")) or 0,
    )


def _parse_junit_xml_bytes(
    raw_bytes: bytes,
    source_path: Path,
    tool_name: str,
) -> tuple[JunitTestCaseOutcome, ...]:
    collector = _JunitXmlCollector()
    parser = expat.ParserCreate()
    parser.StartElementHandler = collector.handle_start
    parser.EndElementHandler = collector.handle_end
    try:
        parser.Parse(raw_bytes, True)
    except (expat.ExpatError, UnicodeDecodeError) as error:
        raise SystemEvalIntegrityError.malformed_report(
            tool_name, source_path, str(error)
        ) from error
    if not collector.cases:
        raise SystemEvalIntegrityError.malformed_report(
            tool_name, source_path, "no <testcase> entries found"
        )
    return tuple(collector.cases)


def _parse_schemathesis_results(
    results: list[object],
    report_path: Path,
) -> SchemathesisReport:
    if not results:
        raise SystemEvalIntegrityError.malformed_report(
            _SCHEMATHESIS_TOOL, report_path, "empty results array"
        )
    passed = 0
    failed = 0
    skipped = 0
    for raw_entry in results:
        if not isinstance(raw_entry, dict):
            raise SystemEvalIntegrityError.malformed_report(
                _SCHEMATHESIS_TOOL, report_path, "invalid result item"
            )
        entry = cast("dict[str, object]", raw_entry)
        status_text = str(entry.get("status", "")).upper()
        if status_text in {"SUCCESS", "PASSED"}:
            passed += 1
        elif status_text in {"SKIPPED", "SKIP"}:
            skipped += 1
        else:
            failed += 1
    return SchemathesisReport(
        source_name=report_path.name,
        checks_total=len(results),
        checks_passed=passed,
        checks_failed=failed,
        skipped_count=skipped,
    )


def _load_json_mapping(path: Path, tool_name: str) -> Mapping[str, object]:
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise SystemEvalIntegrityError.malformed_report(tool_name, path, str(error)) from error
    if not isinstance(loaded, dict):
        raise SystemEvalIntegrityError.malformed_report(tool_name, path, "expected JSON object")
    return cast("dict[str, object]", loaded)


def _read_nonneg_int(raw_value: object, tool_name: str, source_path: Path) -> int:
    parsed = _read_optional_int(raw_value)
    if parsed is None or parsed < 0:
        raise SystemEvalIntegrityError.malformed_report(
            tool_name, source_path, "expected non-negative integer"
        )
    return parsed


def _read_int_default(mapping: Mapping[str, object], key: str, default: int) -> int:
    parsed = _read_optional_int(mapping.get(key))
    return default if parsed is None else parsed


def _read_optional_int(raw_value: object) -> int | None:
    if isinstance(raw_value, bool) or not isinstance(raw_value, int):
        return None
    return raw_value
