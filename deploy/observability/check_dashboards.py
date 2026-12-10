"""Check the Grafana dashboard files of SupportIQ.

The check of the telemetry export and dashboards design (Dashboards, statements 1, 4, and 5),
run by pre-commit on `deploy/observability/dashboards/*.json` (RULE-03). A file fails when:

- its UID is not `supportiq-` followed by its file name without `.json`;
- it lacks the tag `supportiq`, or the links bar of the dashboards with that tag;
- a panel that shows values has no unit (LOG-28);
- a panel has a type that this check does not classify;
- a data source variable chooses a type other than Prometheus, Loki, or Tempo;
- a data source variable lacks the regex of its type, which keeps only the stack's own data
  source on Grafana Cloud;
- a panel, a target, or a query variable names a data source other than a data source variable
  of the dashboard, or names none.

Panels are of two kinds. A panel that shows values, such as a stat or a time series, needs a
unit. A panel that shows no value needs none: a row, a text tile such as the link tiles of
System overview, a list of log lines, or a trace. A row or a text tile has no query and names no
data source. A new panel type is classified here before a dashboard uses it.

It uses only the standard library and runs on Python 3.9 and later, because pre-commit runs it
with the Python that pre-commit itself runs on.

Usage: python check_dashboards.py <dashboard file> ...
Exit status: 0 every file passes, 1 a file fails, 2 wrong usage. Each problem is one line on
standard error: the path, a colon, and the problem.
"""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import cast

UID_PREFIX = "supportiq-"
DASHBOARD_TAG = "supportiq"
LINKS_BAR_TYPE = "dashboards"
VALUE_PANEL_TYPES = frozenset({"bargauge", "gauge", "stat", "table", "timeseries"})
NO_VALUE_PANEL_TYPES = frozenset({"logs", "row", "text", "traces"})
# Panels that show no value and run no query.
STATIC_PANEL_TYPES = frozenset({"row", "text"})
# Grafana Cloud adds data sources of the same types as the stack's own, such as the Loki data
# source of the alert state history, and a data source variable picks the first one by name.
# The regex keeps every name outside Grafana Cloud, such as the local ones, and the stack's own:
# `grafanacloud-<stack>-logs`, `-prom`, and `-traces` (deploy/README.md, Setup order, step 9.4).
DATA_SOURCE_REGEX_BY_TYPE = {
    "loki": "/^(?!grafanacloud-)|-logs$/",
    "prometheus": "/^(?!grafanacloud-)|-prom$/",
    "tempo": "/^(?!grafanacloud-)|-traces$/",
}
DATA_SOURCE_TYPES = frozenset(DATA_SOURCE_REGEX_BY_TYPE)
DATA_SOURCE_VARIABLE_TYPE = "datasource"
QUERY_VARIABLE_TYPE = "query"
# `${name}` or `$name`, the two forms in which Grafana refers to a variable.
VARIABLE_REFERENCE = re.compile(r"^\$(?:\{(?P<braced>\w+)\}|(?P<bare>\w+))$")
EXIT_PASSED = 0
EXIT_FAILED = 1
EXIT_USAGE = 2
USAGE = "usage: python deploy/observability/check_dashboards.py <dashboard file> ..."

JsonObject = Mapping[str, object]


def main(arguments: Sequence[str]) -> int:
    """Check each named file and report every problem on standard error.

    Args:
        arguments: The paths of the dashboard files.

    Returns:
        The exit status: 0 when every file passes, 1 when a file fails, 2 without a file.
    """
    if not arguments:
        sys.stderr.write(USAGE + "\n")
        return EXIT_USAGE
    lines = [f"{path}: {problem}" for path in arguments for problem in check_file(Path(path))]
    sys.stderr.writelines(line + "\n" for line in lines)
    return EXIT_FAILED if lines else EXIT_PASSED


def check_file(path: Path) -> list[str]:
    """Read one dashboard file and return its problems, or none when it passes.

    Args:
        path: The path of the dashboard file.

    Returns:
        One sentence per problem.
    """
    try:
        parsed: object = json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        return [f"cannot be read: {error.strerror or type(error).__name__}"]
    except ValueError as error:
        return [f"is not valid JSON: {error}"]
    dashboard = _object(parsed)
    if dashboard is None:
        return ["is not a JSON object, so it is no dashboard"]
    return check_dashboard(dashboard, expected_uid=UID_PREFIX + path.stem)


def check_dashboard(dashboard: JsonObject, *, expected_uid: str) -> list[str]:
    """Return the problems of one parsed dashboard.

    Args:
        dashboard: The dashboard, as Grafana exports it.
        expected_uid: The fixed UID that its file name gives it.

    Returns:
        One sentence per problem.
    """
    variable_type_by_name = _data_source_variables(dashboard)
    problems = [
        *_uid_problems(dashboard, expected_uid),
        *_tag_problems(dashboard),
        *_links_bar_problems(dashboard),
        *_data_source_variable_problems(dashboard),
        *_data_source_regex_problems(dashboard),
        *_query_variable_problems(dashboard, variable_type_by_name),
    ]
    for panel in _panels(dashboard.get("panels")):
        problems.extend(_panel_problems(panel, variable_type_by_name))
    return problems


def _uid_problems(dashboard: JsonObject, expected_uid: str) -> list[str]:
    uid = dashboard.get("uid")
    if uid == expected_uid:
        return []
    return [f"the uid is {json.dumps(uid)}, not the fixed {json.dumps(expected_uid)}"]


def _tag_problems(dashboard: JsonObject) -> list[str]:
    if DASHBOARD_TAG in _list(dashboard.get("tags")):
        return []
    return [f"lacks the tag {json.dumps(DASHBOARD_TAG)}"]


def _links_bar_problems(dashboard: JsonObject) -> list[str]:
    has_links_bar = any(
        link.get("type") == LINKS_BAR_TYPE and DASHBOARD_TAG in _list(link.get("tags"))
        for link in _objects(dashboard.get("links"))
    )
    if has_links_bar:
        return []
    return [
        f"lacks the links bar: a link of type {json.dumps(LINKS_BAR_TYPE)} "
        f"with the tag {json.dumps(DASHBOARD_TAG)}"
    ]


def _variables(dashboard: JsonObject) -> list[JsonObject]:
    templating = _object(dashboard.get("templating"))
    if templating is None:
        return []
    return _objects(templating.get("list"))


def _data_source_variables(dashboard: JsonObject) -> dict[str, str]:
    return {
        str(variable.get("name")): str(variable.get("query"))
        for variable in _variables(dashboard)
        if variable.get("type") == DATA_SOURCE_VARIABLE_TYPE
    }


def _data_source_variable_problems(dashboard: JsonObject) -> list[str]:
    allowed = ", ".join(sorted(DATA_SOURCE_TYPES))
    return [
        f"the data source variable {json.dumps(name)} chooses the type {json.dumps(kind)}, "
        f"not one of {allowed}"
        for name, kind in _data_source_variables(dashboard).items()
        if kind not in DATA_SOURCE_TYPES
    ]


def _data_source_regex_problems(dashboard: JsonObject) -> list[str]:
    problems: list[str] = []
    for variable in _variables(dashboard):
        expected = DATA_SOURCE_REGEX_BY_TYPE.get(str(variable.get("query")))
        if variable.get("type") != DATA_SOURCE_VARIABLE_TYPE or expected is None:
            continue
        regex = variable.get("regex")
        if regex != expected:
            problems.append(
                f"the data source variable {json.dumps(variable.get('name'))} has the regex "
                f"{json.dumps(regex)}, not {json.dumps(expected)}, which keeps only the "
                "stack's own data source on Grafana Cloud"
            )
    return problems


def _query_variable_problems(
    dashboard: JsonObject, variable_type_by_name: Mapping[str, str]
) -> list[str]:
    problems: list[str] = []
    for variable in _variables(dashboard):
        if variable.get("type") != QUERY_VARIABLE_TYPE:
            continue
        problem = _reference_problem(variable.get("datasource"), variable_type_by_name)
        if problem is not None:
            problems.append(f"the query variable {json.dumps(variable.get('name'))} {problem}")
    return problems


def _panels(panels: object) -> Iterator[JsonObject]:
    """Yield every panel, the panels inside a collapsed row included."""
    for panel in _objects(panels):
        yield panel
        yield from _panels(panel.get("panels"))


def _panel_problems(panel: JsonObject, variable_type_by_name: Mapping[str, str]) -> list[str]:
    name = _panel_name(panel)
    panel_type = panel.get("type")
    if panel_type in STATIC_PANEL_TYPES:
        return _static_panel_problems(panel, name)
    if panel_type not in VALUE_PANEL_TYPES and panel_type not in NO_VALUE_PANEL_TYPES:
        return [
            f"{name} has the type {json.dumps(panel_type)}, which the check does not classify: "
            "add it to the panels that show values or to those that show none"
        ]
    problems = _query_problems(panel, name, variable_type_by_name)
    if panel_type in VALUE_PANEL_TYPES and not _has_unit(panel):
        problems.append(f"{name} shows values but has no unit (LOG-28)")
    return problems


def _static_panel_problems(panel: JsonObject, name: str) -> list[str]:
    problems: list[str] = []
    if panel.get("datasource") is not None:
        problems.append(f"{name} shows no value, so it names no data source")
    if _list(panel.get("targets")):
        problems.append(f"{name} shows no value, so it has no query")
    return problems


def _query_problems(
    panel: JsonObject, name: str, variable_type_by_name: Mapping[str, str]
) -> list[str]:
    problems: list[str] = []
    panel_problem = _reference_problem(panel.get("datasource"), variable_type_by_name)
    if panel_problem is not None:
        problems.append(f"{name} {panel_problem}")
    targets = _objects(panel.get("targets"))
    if not targets:
        problems.append(f"{name} has no query")
    for target in targets:
        target_problem = _reference_problem(target.get("datasource"), variable_type_by_name)
        if target_problem is not None:
            problems.append(f"{name}, query {json.dumps(target.get('refId'))}, {target_problem}")
    return problems


def _reference_problem(reference: object, variable_type_by_name: Mapping[str, str]) -> str | None:
    """Return why a data source reference is not a data source variable, or None when it is."""
    if reference is None:
        return "names no data source, so Grafana would use its default one"
    reference_object = _object(reference)
    uid = reference if reference_object is None else reference_object.get("uid")
    match = VARIABLE_REFERENCE.match(uid) if isinstance(uid, str) else None
    variable_name = None if match is None else match.group("braced") or match.group("bare")
    if variable_name is not None and variable_name in variable_type_by_name:
        return None
    return f"names the data source {json.dumps(uid)}, not a data source variable"


def _has_unit(panel: JsonObject) -> bool:
    field_config = _object(panel.get("fieldConfig"))
    defaults = None if field_config is None else _object(field_config.get("defaults"))
    unit = None if defaults is None else defaults.get("unit")
    return isinstance(unit, str) and unit.strip() != ""


def _panel_name(panel: JsonObject) -> str:
    return f"the panel {json.dumps(panel.get('title'))} (id {json.dumps(panel.get('id'))})"


def _object(value: object) -> JsonObject | None:
    if not isinstance(value, dict):
        return None
    # Boundary parsing: every object that json.loads returns has str keys (PY-12).
    return cast("JsonObject", value)


def _objects(value: object) -> list[JsonObject]:
    """Return the JSON objects of a list, without its other items."""
    return [item for item in map(_object, _list(value)) if item is not None]


def _list(value: object) -> list[object]:
    if not isinstance(value, list):
        return []
    # Boundary parsing: a list that json.loads returns holds only JSON values (PY-12).
    return cast("list[object]", value)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
