"""Only the telemetry setup module imports the log modules of OpenTelemetry Python (ADR-0039).

These modules are not declared stable (ADR-0039, Signals, statement 4), so one module holds every
import of them, and an upgrade touches one place. import-linter folds an external package into
its top-level name, so it cannot tell these modules apart; this scan checks them (RULE-03).
"""

import ast
from pathlib import Path

import app

SOURCE_ROOT = Path(app.__file__).parent
TELEMETRY_MODULE = SOURCE_ROOT / "platform" / "adapters" / "telemetry.py"
LOG_MODULES = (
    "opentelemetry._logs",
    "opentelemetry.sdk._logs",
    "opentelemetry.exporter.otlp.proto.common._log_encoder",
)


def imported_names(node: ast.AST) -> list[str]:
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    if isinstance(node, ast.ImportFrom) and node.module is not None:
        return [node.module]
    return []


def imports_log_modules(module: Path) -> bool:
    tree = ast.parse(module.read_text(encoding="utf-8"), filename=str(module))
    return any(
        name == log_module or name.startswith(f"{log_module}.")
        for node in ast.walk(tree)
        for name in imported_names(node)
        for log_module in LOG_MODULES
    )


def test_only_the_telemetry_setup_module_imports_the_log_modules() -> None:
    importers = [
        module for module in sorted(SOURCE_ROOT.rglob("*.py")) if imports_log_modules(module)
    ]

    assert importers == [TELEMETRY_MODULE]
