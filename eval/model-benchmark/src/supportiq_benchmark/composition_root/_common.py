"""Shared composition-root utilities for SupportIQ benchmark CLIs."""

import logging
import os
import warnings
from pathlib import Path

from supportiq_benchmark.adapters import silence_transformers_logs

__all__ = (
    "DEFAULT_THREADS",
    "EXIT_ERROR",
    "EXIT_SUCCESS",
    "discover_repo_root",
    "extract_release_token",
    "silence_library_logs",
)

DEFAULT_THREADS = 4
EXIT_SUCCESS = 0
EXIT_ERROR = 2
_REPO_ROOT_PARENT_DEPTH = 5


def discover_repo_root(explicit_root: str | None) -> Path:
    """Locate repository root from `--repo-root`, cwd ancestors, or package parents."""
    if explicit_root is not None:
        return Path(explicit_root).resolve()
    current = Path.cwd().resolve()
    for candidate in (current, *current.parents):
        if (candidate / "contracts" / "schemas" / "IntentLabel.yaml").is_file():
            return candidate
    return Path(__file__).resolve().parents[_REPO_ROOT_PARENT_DEPTH]


def extract_release_token() -> str | None:
    """Read optional GitHub Release token for authenticated release downloads."""
    return os.environ.get("SUPPORTIQ_RELEASE_TOKEN") or os.environ.get("GITHUB_TOKEN")


def silence_library_logs() -> None:
    """Suppress noisy Hugging Face / PyTorch INFO logs unless `--verbose` is set."""
    os.environ.setdefault("TRANSFORMERS_VERBOSITY", "error")
    os.environ.setdefault("HF_HUB_VERBOSITY", "error")
    os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
    os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
    for logger_name in (
        "transformers",
        "huggingface_hub",
        "httpx",
        "httpcore",
        "filelock",
        "urllib3",
        "torch",
    ):
        logging.getLogger(logger_name).setLevel(logging.ERROR)
    warnings.filterwarnings("ignore", category=FutureWarning)
    warnings.filterwarnings(
        "ignore",
        category=UserWarning,
        module=r"^(transformers|huggingface_hub|torch)(\.|$)",
    )
    silence_transformers_logs()
