"""Typed exceptions for specialized-tool whole-system NFR evaluation."""

from pathlib import Path
from typing import Self

__all__ = (
    "SystemEvalConfigError",
    "SystemEvalError",
    "SystemEvalIntegrityError",
)


class SystemEvalError(Exception):
    """Root error class for `supportiq-system-eval` failures (PY-20)."""


class SystemEvalConfigError(SystemEvalError):
    """Raised when CLI options or input report paths are invalid."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)

    @classmethod
    def report_not_found(cls, flag_name: str, report_path: Path) -> Self:
        return cls(f"Invalid system-eval configuration: {flag_name} not found at {report_path}")


class SystemEvalIntegrityError(SystemEvalError):
    """Raised when an external specialized-tool output file fails schema validation."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)

    @classmethod
    def malformed_report(cls, tool_name: str, path: Path, detail: str) -> Self:
        return cls(f"System-eval integrity check failed for {tool_name} report {path}: {detail}")
