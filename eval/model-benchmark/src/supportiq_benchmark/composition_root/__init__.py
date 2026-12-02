"""Composition root exposing `supportiq-benchmark` and `supportiq-retrieval-eval` CLIs."""

__all__ = ("main", "retrieval_main")

from supportiq_benchmark.composition_root.cli import main
from supportiq_benchmark.composition_root.retrieval_cli import retrieval_main
