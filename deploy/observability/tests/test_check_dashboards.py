"""Tests of deploy/observability/check_dashboards.py (telemetry design, Testing and evaluation).

Each test runs the check as pre-commit does, in a process of its own, on one file of fixtures/:
the valid file, or a copy of it with one change per problem that the check detects. They use only
the standard library and write no file outside a temporary folder that they remove.

Usage, in the repository root:
    python3 -I -B -m unittest discover -s deploy/observability/tests -t deploy/observability/tests
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

OBSERVABILITY_DIR = Path(__file__).resolve().parents[1]
CHECK_SCRIPT = OBSERVABILITY_DIR / "check_dashboards.py"
DASHBOARDS_DIR = OBSERVABILITY_DIR / "dashboards"
FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
DASHBOARD_COUNT = 6
EXIT_PASSED = 0
EXIT_FAILED = 1
EXIT_USAGE = 2


def run_check(*paths: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603  # the interpreter of this run on the check and fixtures
        [sys.executable, "-I", "-B", str(CHECK_SCRIPT), *map(str, paths)],
        capture_output=True,
        text=True,
        check=False,
    )


def fixture(name: str) -> Path:
    return FIXTURES_DIR / f"{name}.json"


class CheckDashboardsTest(unittest.TestCase):
    def assert_fails_with(self, name: str, problem: str) -> None:
        path = fixture(name)

        result = run_check(path)

        self.assertEqual(result.returncode, EXIT_FAILED)
        self.assertEqual(result.stderr, f"{path}: {problem}\n")

    def test_check_of_the_valid_file_passes_without_output(self) -> None:
        result = run_check(fixture("valid"))

        self.assertEqual((result.returncode, result.stdout, result.stderr), (EXIT_PASSED, "", ""))

    def test_check_of_the_six_dashboards_passes(self) -> None:
        dashboards = sorted(DASHBOARDS_DIR.glob("*.json"))

        result = run_check(*dashboards)

        self.assertEqual(len(dashboards), DASHBOARD_COUNT)
        self.assertEqual((result.returncode, result.stderr), (EXIT_PASSED, ""))

    def test_check_of_a_wrong_uid_fails_and_names_the_fixed_uid(self) -> None:
        self.assert_fails_with(
            "wrong-uid",
            'the uid is "supportiq-another-dashboard", not the fixed "supportiq-wrong-uid"',
        )

    def test_check_without_the_tag_fails(self) -> None:
        self.assert_fails_with("missing-tag", 'lacks the tag "supportiq"')

    def test_check_without_the_links_bar_fails(self) -> None:
        self.assert_fails_with(
            "missing-links-bar",
            'lacks the links bar: a link of type "dashboards" with the tag "supportiq"',
        )

    def test_check_of_a_value_panel_in_a_collapsed_row_without_unit_fails(self) -> None:
        self.assert_fails_with(
            "missing-unit",
            'the panel "Requests per second by route" (id 5) shows values but has no unit (LOG-28)',
        )

    def test_check_of_an_unclassified_panel_type_fails(self) -> None:
        self.assert_fails_with(
            "unclassified-panel-type",
            'the panel "End-to-end p95" (id 3) has the type "piechart", which the check does '
            "not classify: add it to the panels that show values or to those that show none",
        )

    def test_check_of_a_panel_that_names_a_data_source_fails(self) -> None:
        self.assert_fails_with(
            "named-panel-data-source",
            'the panel "End-to-end p95" (id 3) names the data source "prometheus", not a data '
            "source variable",
        )

    def test_check_of_a_query_that_names_a_data_source_fails(self) -> None:
        self.assert_fails_with(
            "named-target-data-source",
            'the panel "Newest warning and error lines" (id 6), query "A", names the data '
            'source "loki", not a data source variable',
        )

    def test_check_of_a_panel_without_data_source_fails(self) -> None:
        self.assert_fails_with(
            "panel-without-data-source",
            'the panel "End-to-end p95" (id 3) names no data source, so Grafana would use its '
            "default one",
        )

    def test_check_of_a_query_variable_that_names_a_data_source_fails(self) -> None:
        self.assert_fails_with(
            "named-variable-data-source",
            'the query variable "route" names the data source "prometheus", not a data source '
            "variable",
        )

    def test_check_of_a_data_source_variable_of_another_type_fails(self) -> None:
        self.assert_fails_with(
            "data-source-variable-of-another-type",
            'the data source variable "logs" chooses the type "mysql", not one of loki, '
            "prometheus, tempo",
        )

    def test_check_of_a_data_source_variable_without_its_regex_fails(self) -> None:
        self.assert_fails_with(
            "data-source-variable-without-regex",
            'the data source variable "logs" has the regex null, not '
            '"/^(?!grafanacloud-)|-logs$/", which keeps only the stack\'s own data source on '
            "Grafana Cloud",
        )

    def test_check_of_a_data_source_variable_with_the_regex_of_another_type_fails(self) -> None:
        self.assert_fails_with(
            "data-source-variable-with-another-regex",
            'the data source variable "logs" has the regex "/^(?!grafanacloud-)|-prom$/", not '
            '"/^(?!grafanacloud-)|-logs$/", which keeps only the stack\'s own data source on '
            "Grafana Cloud",
        )

    def test_check_of_a_text_tile_with_a_query_fails_twice(self) -> None:
        path = fixture("text-tile-with-query")

        result = run_check(path)

        self.assertEqual(result.returncode, EXIT_FAILED)
        self.assertEqual(
            result.stderr,
            f'{path}: the panel "Backend" (id 2) shows no value, so it names no data source\n'
            f'{path}: the panel "Backend" (id 2) shows no value, so it has no query\n',
        )

    def test_check_of_several_files_reports_only_the_failing_one(self) -> None:
        failing = fixture("missing-tag")

        result = run_check(fixture("valid"), failing)

        self.assertEqual(result.returncode, EXIT_FAILED)
        self.assertEqual(result.stderr, f'{failing}: lacks the tag "supportiq"\n')

    def test_check_of_a_file_that_is_not_json_fails(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "broken.json"
            path.write_text("{", encoding="utf-8")

            result = run_check(path)

        self.assertEqual(result.returncode, EXIT_FAILED)
        self.assertTrue(result.stderr.startswith(f"{path}: is not valid JSON: "))

    def test_check_without_a_file_stops_with_its_usage(self) -> None:
        result = run_check()

        self.assertEqual(result.returncode, EXIT_USAGE)
        self.assertTrue(result.stderr.startswith("usage: "))


if __name__ == "__main__":
    unittest.main()
