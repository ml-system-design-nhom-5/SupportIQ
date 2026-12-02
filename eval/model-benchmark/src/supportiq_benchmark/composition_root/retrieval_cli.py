"""CLI composition root for automated NFR-03 retrieval evaluation."""

import argparse
import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from supportiq_benchmark.adapters import (
    HttpAnalysisEndpointAdapter,
    freeze_retrieval_v1_manifest,
    load_bge_embedding_index,
    load_canonical_labels,
    load_retrieval_v1_suite,
    load_transformer_model,
    resolve_bge_encoder_directory,
    resolve_fit3_directory,
)
from supportiq_benchmark.application import (
    RetrievalRunConfig,
    evaluate_retrieval_http,
    evaluate_retrieval_offline,
    serialize_retrieval_report,
)
from supportiq_benchmark.composition_root._common import (
    DEFAULT_THREADS,
    EXIT_ERROR,
    EXIT_SUCCESS,
    discover_repo_root,
    extract_release_token,
    silence_library_logs,
)
from supportiq_benchmark.domain import (
    DEFAULT_CHUNK_MAX_TOKENS,
    DEFAULT_CHUNK_OVERLAP_TOKENS,
    DEFAULT_MAX_CHUNKS_PER_DOC,
    DEFAULT_RELEVANCE_MIN_SCORE,
    DEFAULT_RERANK_WEIGHT,
    DEFAULT_TOP_K_DOCS,
    FetchPolicy,
    IntentName,
    ModelProvenanceKind,
    ModelSpec,
    RetrievalBenchmarkReport,
    RetrievalBenchmarkSuite,
)
from supportiq_benchmark.domain.ports import IntentClassifierPort
from supportiq_benchmark.errors import (
    BenchmarkConfigError,
    BenchmarkError,
    BundleLoadError,
    TaxonomyMismatchError,
)

__all__ = ("retrieval_main",)

_DEFAULT_BGE_NAME = "BAAI/bge-small-en-v1.5"
_DEFAULT_LATENCY_CAP = 200


class _RetrievalNamespace(argparse.Namespace):
    """Typed argparse namespace avoiding `Any` under strict Pyright."""

    repo_root: str | None = None
    encoder_path: str | None = None
    fit3_path: str | None = None
    no_rerank: bool = False
    relevance_min_score: float = DEFAULT_RELEVANCE_MIN_SCORE
    rerank_weight: float = DEFAULT_RERANK_WEIGHT
    top_k: int = DEFAULT_TOP_K_DOCS
    threads: int = DEFAULT_THREADS
    latency_cap: int = _DEFAULT_LATENCY_CAP
    offline: bool = False
    allow_unfrozen: bool = False
    freeze_manifest: bool = False
    ai_service_url: str | None = None
    service_token: str | None = None
    verbose: bool = False
    json_out: str | None = None


def retrieval_main(argv: Sequence[str] | None = None) -> int:
    """Execute NFR-03 retrieval evaluation across 1,000 cases and report tables."""
    args = _build_parser().parse_args(
        list(argv) if argv is not None else None,
        namespace=_RetrievalNamespace(),
    )
    if not args.verbose:
        silence_library_logs()

    try:
        repo_root = discover_repo_root(args.repo_root)
        if args.freeze_manifest:
            manifest_path = freeze_retrieval_v1_manifest(repo_root)
            sys.stdout.write(f"Froze retrieval/v1 manifest checksums at {manifest_path}\n")
            return EXIT_SUCCESS
        return _run_evaluation(args, repo_root=repo_root, release_token=extract_release_token())
    except BenchmarkError as error:
        sys.stderr.write(f"Error: {error}\n")
        return EXIT_ERROR


def _run_evaluation(
    args: _RetrievalNamespace,
    *,
    repo_root: Path,
    release_token: str | None,
) -> int:
    suite = load_retrieval_v1_suite(
        repo_root,
        verify_manifest=not args.allow_unfrozen,
        verify_no_intent_overlap=True,
    )
    run_config = RetrievalRunConfig(
        cpu_threads=args.threads,
        relevance_min_score=args.relevance_min_score,
        rerank_weight=args.rerank_weight,
        top_k=args.top_k,
        max_chunks_per_doc=DEFAULT_MAX_CHUNKS_PER_DOC,
        chunk_max_tokens=DEFAULT_CHUNK_MAX_TOKENS,
        chunk_overlap_tokens=DEFAULT_CHUNK_OVERLAP_TOKENS,
        latency_sample_cap=args.latency_cap,
    )
    if args.ai_service_url is not None:
        report = _run_http_mode(
            args, base_url=args.ai_service_url, suite=suite, run_config=run_config
        )
    else:
        report = _run_offline_mode(
            args,
            repo_root=repo_root,
            suite=suite,
            run_config=run_config,
            release_token=release_token,
        )

    sys.stdout.write(report.rendered_report)
    if args.json_out is not None:
        export_path = Path(args.json_out)
        export_path.parent.mkdir(parents=True, exist_ok=True)
        payload = serialize_retrieval_report(report)
        export_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return EXIT_SUCCESS


def _run_http_mode(
    args: _RetrievalNamespace,
    *,
    base_url: str,
    suite: RetrievalBenchmarkSuite,
    run_config: RetrievalRunConfig,
) -> RetrievalBenchmarkReport:
    token = (
        args.service_token
        or os.environ.get("AI_SERVICE_TOKEN")
        or os.environ.get("SERVICE_TOKEN")
        or ""
    )
    if not token.strip():
        raise BenchmarkConfigError.missing_service_token()
    endpoint = HttpAnalysisEndpointAdapter(base_url, token)
    return evaluate_retrieval_http(
        suite,
        endpoint=endpoint,
        endpoint_label=base_url,
        run_config=run_config,
    )


def _run_offline_mode(
    args: _RetrievalNamespace,
    *,
    repo_root: Path,
    suite: RetrievalBenchmarkSuite,
    run_config: RetrievalRunConfig,
    release_token: str | None,
) -> RetrievalBenchmarkReport:
    fetch_policy = FetchPolicy.CACHE_ONLY if args.offline else FetchPolicy.ALLOW_NETWORK
    explicit_encoder = Path(args.encoder_path) if args.encoder_path else None
    encoder_dir = resolve_bge_encoder_directory(
        explicit_encoder,
        fetch_policy=fetch_policy,
        release_token=release_token,
    )
    if encoder_dir is None:
        raise BenchmarkConfigError.missing_bge_encoder(explicit_encoder or _DEFAULT_BGE_NAME)

    index_builder = load_bge_embedding_index(
        _DEFAULT_BGE_NAME,
        encoder_dir,
        cpu_threads=args.threads,
        fetch_policy=FetchPolicy.CACHE_ONLY,
    )
    labels = load_canonical_labels(repo_root)
    classifier_spec, classifier = _load_optional_fit3(
        args,
        labels=labels,
        fetch_policy=fetch_policy,
        release_token=release_token,
    )
    return evaluate_retrieval_offline(
        suite,
        index_builder=index_builder,
        classifier_spec=classifier_spec,
        classifier=classifier,
        labels=labels,
        run_config=run_config,
    )


def _load_optional_fit3(
    args: _RetrievalNamespace,
    *,
    labels: tuple[IntentName, ...],
    fetch_policy: FetchPolicy,
    release_token: str | None,
) -> tuple[ModelSpec | None, IntentClassifierPort | None]:
    if args.no_rerank:
        return (None, None)
    spec = ModelSpec("fit3-v19", "Fit3 (fit3-v19)", ModelProvenanceKind.DOMAIN_AND_OOD_REFINED)
    explicit_dir = Path(args.fit3_path) if args.fit3_path else None
    fit3_dir = resolve_fit3_directory(
        explicit_dir,
        fetch_policy=fetch_policy,
        release_token=release_token,
    )
    if fit3_dir is None:
        if explicit_dir is not None:
            raise BundleLoadError.missing_model_folder(spec.model_id, explicit_dir)
        sys.stderr.write(
            "Note: fit3-v19 not available in local cache; running content-only lambda=0.0\n"
        )
        return (None, None)
    try:
        classifier, _ = load_transformer_model(
            spec.model_id,
            fit3_dir,
            labels,
            cpu_threads=args.threads,
            fetch_policy=FetchPolicy.CACHE_ONLY,
        )
    except BundleLoadError, TaxonomyMismatchError:
        if explicit_dir is not None:
            raise
        sys.stderr.write("Note: fit3-v19 failed to load; running content-only lambda=0.0\n")
        return (None, None)
    return (spec, classifier)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run SupportIQ NFR-03 retrieval and source-lifecycle benchmark."
    )
    parser.add_argument("--repo-root", default=None, help="Repository root path")
    parser.add_argument("--encoder-path", default=None, help="Extracted BGE encoder directory")
    parser.add_argument("--fit3-path", default=None, help="Extracted fit3-v19 directory")
    parser.add_argument(
        "--no-rerank",
        action="store_true",
        help="Skip Fit3 loading and evaluate content-only BGE retrieval (lambda=0.0)",
    )
    parser.add_argument(
        "--relevance-min-score",
        type=float,
        default=DEFAULT_RELEVANCE_MIN_SCORE,
        help="Minimum cosine similarity cutoff (default 0.55)",
    )
    parser.add_argument(
        "--rerank-weight",
        type=float,
        default=DEFAULT_RERANK_WEIGHT,
        help="Intent rerank weight lambda (default 0.15)",
    )
    parser.add_argument(
        "--top-k",
        type=int,
        default=DEFAULT_TOP_K_DOCS,
        help="Top-k docs (default 3)",
    )
    parser.add_argument("--threads", type=int, default=DEFAULT_THREADS, help="CPU thread count")
    parser.add_argument(
        "--latency-cap",
        type=int,
        default=_DEFAULT_LATENCY_CAP,
        help="Unbatched query count sampled for p50/p95 CPU latency",
    )
    parser.add_argument("--offline", action="store_true", help="Use local cache only")
    parser.add_argument(
        "--allow-unfrozen",
        action="store_true",
        help="Allow running when retrieval/v1/manifest.json has no frozen SHA-256 table yet",
    )
    parser.add_argument(
        "--freeze-manifest",
        action="store_true",
        help="Validate retrieval/v1/ dataset integrity and freeze real SHA-256 digests",
    )
    parser.add_argument(
        "--ai-service-url",
        default=None,
        help="Optional live ai-service base URL (Mode B HTTP /v1/analyses evaluation)",
    )
    parser.add_argument(
        "--service-token",
        default=None,
        help="Optional Bearer service token (defaults to AI_SERVICE_TOKEN / SERVICE_TOKEN env)",
    )
    parser.add_argument("--verbose", action="store_true", help="Show library logs")
    parser.add_argument("--json-out", default=None, help="Write JSON results to file")
    return parser
