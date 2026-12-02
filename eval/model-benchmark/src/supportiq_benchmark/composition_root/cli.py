"""CLI composition root wiring model loaders, benchmark runner, and stdout output."""

import argparse
import json
import logging
import os
import sys
import warnings
from collections.abc import Sequence
from pathlib import Path

from supportiq_benchmark.adapters import (
    find_baseline_model_dir,
    load_bitext_holdout_suite,
    load_gate_reference,
    load_intent_v2_suite,
    load_legacy_baseline_model,
    load_transformer_model,
    resolve_baselines_root,
    resolve_fit3_directory,
    resolve_v1_directory,
    silence_transformers_logs,
)
from supportiq_benchmark.application import (
    BenchmarkRunConfig,
    JsonValue,
    evaluate_inventory,
    serialize_run_result,
)
from supportiq_benchmark.domain import (
    DEFAULT_MIN_TOP_PROBABILITY,
    DEFAULT_MIN_TOP_TWO_GAP,
    SENSITIVE_INTENTS,
    FetchPolicy,
    GateReferenceSummary,
    IntentName,
    ModelProvenanceKind,
    ModelSpec,
    PlaceholderMode,
    RoutingThresholds,
)
from supportiq_benchmark.domain.ports import (
    LoadedModelEntry,
    MissingModelEntry,
    ModelInventoryEntry,
)
from supportiq_benchmark.errors import (
    BenchmarkError,
    BundleLoadError,
    ChecksumMismatchError,
    DownloadFailedError,
    TaxonomyMismatchError,
)

__all__ = ("main",)

_DEFAULT_HF_MODEL = "abdulmuinnn/supportpilot-distilbert"
_DEFAULT_THREADS = 4
_DEFAULT_GATE_REL_PATH = Path("eval") / "releases" / "release-2026-12-01-01" / "gate-run.json"
_BASELINE_SPECS = (
    ("multinomial_nb", "MultinomialNB (03-11)"),
    ("logistic_regression", "LogReg (03-11)"),
    ("linear_svm", "LinearSVC (03-11)"),
)
_REPO_ROOT_PARENT_DEPTH = 5
_EXIT_SUCCESS = 0
_EXIT_ERROR = 2


class _BenchmarkNamespace(argparse.Namespace):
    """Typed argparse target avoiding `Any` attribute lookups under strict Pyright."""

    repo_root: str | None = None
    baselines_path: str | None = None
    hf_model: str = _DEFAULT_HF_MODEL
    fit3_path: str | None = None
    include_v1: bool = False
    v1_path: str | None = None
    bitext_test: str | None = None
    gate_run: str | None = None
    normalize_placeholders: bool = False
    threads: int = _DEFAULT_THREADS
    offline: bool = False
    verbose: bool = False
    json_out: str | None = None


def main(argv: Sequence[str] | None = None) -> int:
    """Run the offline objective comparison benchmark and print tables to stdout."""
    parser = _build_parser()
    args = parser.parse_args(
        list(argv) if argv is not None else None,
        namespace=_BenchmarkNamespace(),
    )
    if not args.verbose:
        _silence_library_logs()

    try:
        repo_root = _discover_repo_root(args.repo_root)
        release_token = os.environ.get("SUPPORTIQ_RELEASE_TOKEN") or os.environ.get("GITHUB_TOKEN")
        return _execute_benchmark(args, repo_root=repo_root, release_token=release_token)
    except BenchmarkError as error:
        sys.stderr.write(f"Error: {error}\n")
        return _EXIT_ERROR


def _execute_benchmark(
    args: _BenchmarkNamespace,
    *,
    repo_root: Path,
    release_token: str | None,
) -> int:
    placeholder_mode = (
        PlaceholderMode.TYPE_ONLY if args.normalize_placeholders else PlaceholderMode.RAW
    )
    fetch_policy = FetchPolicy.CACHE_ONLY if args.offline else FetchPolicy.ALLOW_NETWORK
    suite = load_intent_v2_suite(repo_root, placeholder_mode=placeholder_mode)
    inventory = _build_inventory(
        args,
        labels=suite.labels,
        fetch_policy=fetch_policy,
        release_token=release_token,
    )
    gate_summary = _resolve_gate_summary(args.gate_run, repo_root)
    thresholds = RoutingThresholds(
        min_top_probability=DEFAULT_MIN_TOP_PROBABILITY,
        min_top_two_gap=DEFAULT_MIN_TOP_TWO_GAP,
        sensitive_intents=SENSITIVE_INTENTS,
        sensitive_intent_min_probability=DEFAULT_MIN_TOP_TWO_GAP,
    )
    run_config = BenchmarkRunConfig(
        cpu_threads=args.threads,
        thresholds=thresholds,
        gate_reference=gate_summary,
    )
    primary_result = evaluate_inventory(suite, inventory, run_config)
    sys.stdout.write(primary_result.rendered_report)

    export_payload: dict[str, JsonValue] = {"intent_v2": serialize_run_result(primary_result)}
    if args.bitext_test is not None:
        bitext_suite = load_bitext_holdout_suite(
            Path(args.bitext_test),
            suite.labels,
            placeholder_mode=placeholder_mode,
        )
        bitext_result = evaluate_inventory(bitext_suite, inventory, run_config)
        sys.stdout.write("\n" + bitext_result.rendered_report)
        export_payload["bitext_holdout"] = serialize_run_result(bitext_result)

    if args.json_out is not None:
        export_path = Path(args.json_out)
        export_path.parent.mkdir(parents=True, exist_ok=True)
        export_path.write_text(json.dumps(export_payload, indent=2) + "\n", encoding="utf-8")
    return _EXIT_SUCCESS


def _build_inventory(
    args: _BenchmarkNamespace,
    *,
    labels: tuple[IntentName, ...],
    fetch_policy: FetchPolicy,
    release_token: str | None,
) -> tuple[ModelInventoryEntry, ...]:
    entries: list[ModelInventoryEntry] = []
    entries.extend(
        _load_baselines(
            args.baselines_path,
            labels=labels,
            fetch_policy=fetch_policy,
            release_token=release_token,
        )
    )
    entries.append(
        _load_hf_candidate(
            args.hf_model,
            labels=labels,
            cpu_threads=args.threads,
            fetch_policy=fetch_policy,
        )
    )
    if args.include_v1:
        entries.append(
            _load_v1_candidate(
                args.v1_path,
                labels=labels,
                cpu_threads=args.threads,
                fetch_policy=fetch_policy,
                release_token=release_token,
            )
        )
    entries.append(
        _load_fit3_candidate(
            args.fit3_path,
            labels=labels,
            cpu_threads=args.threads,
            fetch_policy=fetch_policy,
            release_token=release_token,
        )
    )
    return tuple(entries)


def _load_baselines(
    explicit_dir: str | None,
    *,
    labels: tuple[IntentName, ...],
    fetch_policy: FetchPolicy,
    release_token: str | None,
) -> tuple[ModelInventoryEntry, ...]:
    explicit_path = Path(explicit_dir) if explicit_dir else None
    try:
        root_dir = resolve_baselines_root(
            explicit_path,
            fetch_policy=fetch_policy,
            release_token=release_token,
        )
    except (DownloadFailedError, ChecksumMismatchError) as error:
        return tuple(
            MissingModelEntry(
                spec=ModelSpec(model_id, display_name, ModelProvenanceKind.INDEPENDENT_SPLIT),
                status="missing",
                reason=str(error),
            )
            for model_id, display_name in _BASELINE_SPECS
        )

    entries: list[ModelInventoryEntry] = []
    for model_id, display_name in _BASELINE_SPECS:
        spec = ModelSpec(model_id, display_name, ModelProvenanceKind.INDEPENDENT_SPLIT)
        if root_dir is None:
            entries.append(
                MissingModelEntry(spec, "missing", "Archived baseline bundle not cached offline")
            )
            continue
        model_dir = find_baseline_model_dir(root_dir, model_id)
        if model_dir is None:
            entries.append(MissingModelEntry(spec, "missing", f"Missing {model_id}/bundle.joblib"))
            continue
        entries.append(_safe_load_baseline(spec, model_dir, labels))
    return tuple(entries)


def _safe_load_baseline(
    spec: ModelSpec,
    model_dir: Path,
    labels: tuple[IntentName, ...],
) -> ModelInventoryEntry:
    try:
        classifier = load_legacy_baseline_model(spec.model_id, model_dir, labels)
    except TaxonomyMismatchError as error:
        return MissingModelEntry(spec, "incompatible", str(error))
    except BundleLoadError as error:
        return MissingModelEntry(spec, "missing", str(error))
    return LoadedModelEntry(spec=spec, classifier=classifier, training_texts=())


def _load_hf_candidate(
    model_name: str,
    *,
    labels: tuple[IntentName, ...],
    cpu_threads: int,
    fetch_policy: FetchPolicy,
) -> ModelInventoryEntry:
    spec = ModelSpec("hf_pretrained", model_name, ModelProvenanceKind.EXTERNAL_HF_UNVERIFIED)
    local_candidate = Path(model_name)
    source: str | Path = local_candidate if local_candidate.exists() else model_name
    effective_policy = FetchPolicy.CACHE_ONLY if isinstance(source, Path) else fetch_policy
    return _safe_load_transformer(
        spec,
        source,
        labels=labels,
        cpu_threads=cpu_threads,
        fetch_policy=effective_policy,
    )


def _load_v1_candidate(
    explicit_dir: str | None,
    *,
    labels: tuple[IntentName, ...],
    cpu_threads: int,
    fetch_policy: FetchPolicy,
    release_token: str | None,
) -> ModelInventoryEntry:
    spec = ModelSpec("v1.0.0", "DistilBERT v1.0", ModelProvenanceKind.INDEPENDENT_SPLIT)
    explicit_path = Path(explicit_dir) if explicit_dir else None
    try:
        model_dir = resolve_v1_directory(
            explicit_path,
            fetch_policy=fetch_policy,
            release_token=release_token,
        )
    except (DownloadFailedError, ChecksumMismatchError) as error:
        return MissingModelEntry(spec, "missing", str(error))
    if model_dir is None:
        return MissingModelEntry(spec, "missing", "v1.0.0 archive not cached offline")
    return _safe_load_transformer(
        spec,
        model_dir,
        labels=labels,
        cpu_threads=cpu_threads,
        fetch_policy=FetchPolicy.CACHE_ONLY,
    )


def _load_fit3_candidate(
    explicit_dir: str | None,
    *,
    labels: tuple[IntentName, ...],
    cpu_threads: int,
    fetch_policy: FetchPolicy,
    release_token: str | None,
) -> ModelInventoryEntry:
    spec = ModelSpec("fit3-v19", "Fit3 (fit3-v19)", ModelProvenanceKind.DOMAIN_AND_OOD_REFINED)
    explicit_path = Path(explicit_dir) if explicit_dir else None
    try:
        model_dir = resolve_fit3_directory(
            explicit_path,
            fetch_policy=fetch_policy,
            release_token=release_token,
        )
    except (DownloadFailedError, ChecksumMismatchError) as error:
        return MissingModelEntry(spec, "missing", str(error))
    if model_dir is None:
        return MissingModelEntry(spec, "missing", "fit3-v19 archive not cached offline")
    return _safe_load_transformer(
        spec,
        model_dir,
        labels=labels,
        cpu_threads=cpu_threads,
        fetch_policy=FetchPolicy.CACHE_ONLY,
    )


def _safe_load_transformer(
    spec: ModelSpec,
    source: str | Path,
    *,
    labels: tuple[IntentName, ...],
    cpu_threads: int,
    fetch_policy: FetchPolicy,
) -> ModelInventoryEntry:
    try:
        classifier, training_texts = load_transformer_model(
            spec.model_id,
            source,
            labels,
            cpu_threads=cpu_threads,
            fetch_policy=fetch_policy,
        )
    except TaxonomyMismatchError as error:
        return MissingModelEntry(spec, "incompatible", str(error))
    except BundleLoadError as error:
        return MissingModelEntry(spec, "missing", str(error))
    return LoadedModelEntry(spec=spec, classifier=classifier, training_texts=training_texts)


def _resolve_gate_summary(
    explicit_path: str | None,
    repo_root: Path,
) -> GateReferenceSummary | None:
    candidate = Path(explicit_path) if explicit_path else (repo_root / _DEFAULT_GATE_REL_PATH)
    if not candidate.is_file():
        return None
    return load_gate_reference(candidate)


def _discover_repo_root(explicit_root: str | None) -> Path:
    if explicit_root is not None:
        return Path(explicit_root).resolve()
    current = Path.cwd().resolve()
    for candidate in (current, *current.parents):
        if (candidate / "contracts" / "schemas" / "IntentLabel.yaml").is_file():
            return candidate
    return Path(__file__).resolve().parents[_REPO_ROOT_PARENT_DEPTH]


def _silence_library_logs() -> None:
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


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run SupportIQ objective intent-classifier benchmark tables."
    )
    parser.add_argument("--repo-root", default=None, help="Repository root path")
    parser.add_argument("--baselines-path", default=None, help="Extracted baselines folder")
    parser.add_argument("--hf-model", default=_DEFAULT_HF_MODEL, help="Hugging Face model ID")
    parser.add_argument("--fit3-path", default=None, help="Extracted fit3-v19 folder")
    parser.add_argument("--include-v1", action="store_true", help="Include v1.0.0 DistilBERT")
    parser.add_argument("--v1-path", default=None, help="Extracted v1.0.0 folder")
    parser.add_argument("--bitext-test", default=None, help="Optional Bitext hold-out CSV")
    parser.add_argument("--gate-run", default=None, help="Optional gate-run.json path")
    parser.add_argument(
        "--normalize-placeholders",
        action="store_true",
        help="Strip numbered suffixes like [ORDER_ID_1] -> [ORDER_ID] for all models",
    )
    parser.add_argument("--threads", type=int, default=_DEFAULT_THREADS, help="CPU thread count")
    parser.add_argument("--offline", action="store_true", help="Use local cache only")
    parser.add_argument("--verbose", action="store_true", help="Show library logs")
    parser.add_argument("--json-out", default=None, help="Write JSON results to file")
    return parser
