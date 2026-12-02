"""Application layer orchestrating NFR-03 offline and HTTP retrieval benchmarks."""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

from supportiq_benchmark.application.runner import JsonValue
from supportiq_benchmark.domain import (
    DEFAULT_CHUNK_MAX_TOKENS,
    DEFAULT_CHUNK_OVERLAP_TOKENS,
    DEFAULT_MAX_CHUNKS_PER_DOC,
    DEFAULT_RELEVANCE_MIN_SCORE,
    DEFAULT_RERANK_WEIGHT,
    DEFAULT_TOP_K_DOCS,
    NFR03_TARGET_RECALL_AT_3,
    AssessedRetrieval,
    IntentName,
    KbDocumentRecord,
    LifecycleFaultCase,
    LifecycleFaultSummary,
    ModelSpec,
    PerDocRetrievalMetric,
    RawDocumentMatch,
    RetrievalBenchmarkReport,
    RetrievalBenchmarkSuite,
    RetrievalCase,
    RetrievalModeMetrics,
    compute_percentile,
    compute_query_recall,
    compute_query_reciprocal_rank,
    rank_and_assess_matches,
    render_retrieval_terminal_report,
)
from supportiq_benchmark.domain.ports import (
    AnalysisEndpointPort,
    IndexedCorpusPort,
    IntentClassifierPort,
    TextEmbeddingIndexPort,
)

__all__ = (
    "RetrievalRunConfig",
    "evaluate_retrieval_http",
    "evaluate_retrieval_offline",
    "serialize_retrieval_report",
)

_DEFAULT_LATENCY_SAMPLE_CAP = 200
_PERCENTILE_50 = 50.0
_PERCENTILE_95 = 95.0
_CLASSIFY_BATCH_SIZE = 64
_NEGATIVE_SLICE = "negative_unanswerable"
_CLEAN_SLICE = "answerable_clean"
_NOISY_SLICE = "answerable_noisy"
_HARD_SLICE = "answerable_hard_or_cross_doc"
_OOS_INTENT_DOC_ID = "POL-ORD-003"


@dataclass(frozen=True, slots=True)
class RetrievalRunConfig:
    """Parameters governing indexing, search thresholds, reranking, and timing sampling."""

    cpu_threads: int
    relevance_min_score: float = DEFAULT_RELEVANCE_MIN_SCORE
    rerank_weight: float = DEFAULT_RERANK_WEIGHT
    top_k: int = DEFAULT_TOP_K_DOCS
    max_chunks_per_doc: int = DEFAULT_MAX_CHUNKS_PER_DOC
    chunk_max_tokens: int = DEFAULT_CHUNK_MAX_TOKENS
    chunk_overlap_tokens: int = DEFAULT_CHUNK_OVERLAP_TOKENS
    latency_sample_cap: int = _DEFAULT_LATENCY_SAMPLE_CAP


@dataclass(frozen=True, slots=True)
class _IntentSignal:
    top_intent: str | None
    probabilities: dict[str, float]


def evaluate_retrieval_offline(
    suite: RetrievalBenchmarkSuite,
    *,
    index_builder: TextEmbeddingIndexPort,
    classifier_spec: ModelSpec | None,
    classifier: IntentClassifierPort | None,
    labels: tuple[IntentName, ...],
    run_config: RetrievalRunConfig,
) -> RetrievalBenchmarkReport:
    """Measure NFR-03 retrieval quality (`lambda=0` vs `0.15`) and all 150 fault cases."""
    main_corpus = index_builder.build_document_index(
        suite.kb_documents,
        max_tokens=run_config.chunk_max_tokens,
        overlap_tokens=run_config.chunk_overlap_tokens,
    )
    query_texts = [case.text for case in suite.cases]
    raw_matches_list = main_corpus.search_batch(
        query_texts,
        relevance_min_score=run_config.relevance_min_score,
        max_chunks_per_doc=run_config.max_chunks_per_doc,
    )
    p50_ms, p95_ms = _measure_single_query_latency(main_corpus, suite.cases, run_config)

    case_signals = _predict_signals(query_texts, classifier, labels)
    base_metrics = _score_offline_mode(
        suite,
        raw_matches_list=raw_matches_list,
        signals=case_signals,
        mode_name="Content-Only (BGE)",
        rerank_weight=0.0,
        run_config=run_config,
        latency=(p50_ms, p95_ms),
    )

    modes: list[RetrievalModeMetrics] = [base_metrics]
    active_weight = 0.0
    intent_name: str | None = None
    if classifier is not None and classifier_spec is not None:
        active_weight = run_config.rerank_weight
        intent_name = classifier_spec.display_name
        reranked_metrics = _score_offline_mode(
            suite,
            raw_matches_list=raw_matches_list,
            signals=case_signals,
            mode_name=f"Reranked ({intent_name})",
            rerank_weight=active_weight,
            run_config=run_config,
            latency=(p50_ms, p95_ms),
        )
        modes.append(reranked_metrics)

    lifecycle_summaries = _evaluate_offline_lifecycle(
        suite,
        index_builder=index_builder,
        main_corpus=main_corpus,
        classifier=classifier,
        labels=labels,
        rerank_weight=active_weight,
        run_config=run_config,
    )
    return _finalize_report(
        suite,
        encoder_name=index_builder.encoder_name,
        intent_model_name=intent_name,
        run_config=run_config,
        mode_metrics=tuple(modes),
        lifecycle_summaries=lifecycle_summaries,
    )


def evaluate_retrieval_http(
    suite: RetrievalBenchmarkSuite,
    *,
    endpoint: AnalysisEndpointPort,
    endpoint_label: str,
    run_config: RetrievalRunConfig,
) -> RetrievalBenchmarkReport:
    """Measure NFR-03 retrieval via live HTTP `POST /v1/analyses` contract calls."""
    valid_doc_lists: list[tuple[str, ...]] = []
    latencies_ms: list[float] = []
    for case in suite.cases:
        outcome = endpoint.analyze(case.text, as_of_iso=case.as_of.isoformat())
        valid_doc_lists.append(outcome.valid_doc_ids)
        latencies_ms.append(outcome.elapsed_ms)

    latency_pair = (
        compute_percentile(latencies_ms, _PERCENTILE_50),
        compute_percentile(latencies_ms, _PERCENTILE_95),
    )
    metrics = _compute_mode_metrics_from_docs(
        suite,
        valid_doc_lists=valid_doc_lists,
        mode_name=endpoint_label,
        rerank_weight=run_config.rerank_weight,
        latency=latency_pair,
    )
    lifecycle_summaries = _evaluate_http_lifecycle(suite, endpoint=endpoint)
    return _finalize_report(
        suite,
        encoder_name=endpoint_label,
        intent_model_name="server-pipeline",
        run_config=run_config,
        mode_metrics=(metrics,),
        lifecycle_summaries=lifecycle_summaries,
    )


def serialize_retrieval_report(report: RetrievalBenchmarkReport) -> dict[str, JsonValue]:
    """Serialize retrieval benchmark outputs for JSON export and `supportiq-benchmark`."""
    applicable = [entry for entry in report.lifecycle_summaries if entry.applicable]
    lifecycle_passed = sum(entry.passed for entry in applicable)
    lifecycle_total = sum(entry.total for entry in applicable)
    base_recall = report.mode_metrics[0].recall_at_3
    final_recall = report.mode_metrics[-1].recall_at_3
    passed_target = (
        final_recall >= NFR03_TARGET_RECALL_AT_3
        and lifecycle_total > 0
        and lifecycle_passed == lifecycle_total
    )
    return {
        "summary": {
            "dataset_name": report.dataset_name,
            "encoder_name": report.encoder_name,
            "intent_model_name": report.intent_model_name,
            "relevance_min_score": report.relevance_min_score,
            "top_k": report.top_k,
            "base_recall_at_3": base_recall,
            "reranked_recall_at_3": final_recall,
            "lifecycle_passed": lifecycle_passed,
            "lifecycle_total": lifecycle_total,
            "passed_target": passed_target,
        },
        "modes": [_serialize_mode(mode) for mode in report.mode_metrics],
        "lifecycle": [
            {
                "fault_type": entry.fault_type,
                "expected_reason_code": entry.expected_reason_code,
                "passed": entry.passed,
                "total": entry.total,
                "applicable": entry.applicable,
            }
            for entry in report.lifecycle_summaries
        ],
    }


def _finalize_report(
    suite: RetrievalBenchmarkSuite,
    *,
    encoder_name: str,
    intent_model_name: str | None,
    run_config: RetrievalRunConfig,
    mode_metrics: tuple[RetrievalModeMetrics, ...],
    lifecycle_summaries: tuple[LifecycleFaultSummary, ...],
) -> RetrievalBenchmarkReport:
    rendered = render_retrieval_terminal_report(
        suite,
        encoder_name=encoder_name,
        intent_model_name=intent_model_name,
        relevance_min_score=run_config.relevance_min_score,
        top_k=run_config.top_k,
        mode_metrics=mode_metrics,
        lifecycle_summaries=lifecycle_summaries,
    )
    return RetrievalBenchmarkReport(
        dataset_name=suite.name,
        encoder_name=encoder_name,
        intent_model_name=intent_model_name,
        relevance_min_score=run_config.relevance_min_score,
        top_k=run_config.top_k,
        mode_metrics=mode_metrics,
        lifecycle_summaries=lifecycle_summaries,
        rendered_report=rendered,
    )


def _measure_single_query_latency(
    corpus: IndexedCorpusPort,
    cases: Sequence[RetrievalCase],
    run_config: RetrievalRunConfig,
) -> tuple[float | None, float | None]:
    sample = cases[: run_config.latency_sample_cap]
    if not sample:
        return (None, None)
    latencies: list[float] = []
    for case in sample:
        timed = corpus.search_timed(
            case.text,
            relevance_min_score=run_config.relevance_min_score,
            max_chunks_per_doc=run_config.max_chunks_per_doc,
        )
        if timed.elapsed_ms is not None:
            latencies.append(timed.elapsed_ms)
    if not latencies:
        return (None, None)
    return (
        compute_percentile(latencies, _PERCENTILE_50),
        compute_percentile(latencies, _PERCENTILE_95),
    )


def _predict_signals(
    texts: Sequence[str],
    classifier: IntentClassifierPort | None,
    labels: tuple[IntentName, ...],
) -> tuple[_IntentSignal, ...]:
    if classifier is None:
        return tuple(_IntentSignal(top_intent=None, probabilities={}) for _ in texts)
    signals: list[_IntentSignal] = []
    for offset in range(0, len(texts), _CLASSIFY_BATCH_SIZE):
        batch = texts[offset : offset + _CLASSIFY_BATCH_SIZE]
        for pred in classifier.classify_batch(batch, labels):
            prob_map: dict[str, float] = {}
            if pred.probabilities is not None:
                prob_map = {
                    str(label): float(prob)
                    for label, prob in zip(labels, pred.probabilities, strict=True)
                }
            signals.append(
                _IntentSignal(top_intent=str(pred.predicted_intent), probabilities=prob_map)
            )
    return tuple(signals)


def _score_offline_mode(
    suite: RetrievalBenchmarkSuite,
    *,
    raw_matches_list: Sequence[tuple[RawDocumentMatch, ...]],
    signals: Sequence[_IntentSignal],
    mode_name: str,
    rerank_weight: float,
    run_config: RetrievalRunConfig,
    latency: tuple[float | None, float | None],
) -> RetrievalModeMetrics:
    valid_doc_lists: list[tuple[str, ...]] = []
    for case, matches, signal in zip(suite.cases, raw_matches_list, signals, strict=True):
        assessed: AssessedRetrieval = rank_and_assess_matches(
            matches,
            as_of=case.as_of,
            top_intent=signal.top_intent,
            intent_probabilities=signal.probabilities,
            rerank_weight=rerank_weight,
            top_k=run_config.top_k,
        )
        valid_doc_lists.append(assessed.valid_doc_ids())
    return _compute_mode_metrics_from_docs(
        suite,
        valid_doc_lists=valid_doc_lists,
        mode_name=mode_name,
        rerank_weight=rerank_weight,
        latency=latency,
    )


def _compute_mode_metrics_from_docs(
    suite: RetrievalBenchmarkSuite,
    *,
    valid_doc_lists: Sequence[tuple[str, ...]],
    mode_name: str,
    rerank_weight: float,
    latency: tuple[float | None, float | None],
) -> RetrievalModeMetrics:
    paired = list(zip(suite.cases, valid_doc_lists, strict=True))
    answerable = [(case, docs) for case, docs in paired if case.slice_name != _NEGATIVE_SLICE]
    negative = [(case, docs) for case, docs in paired if case.slice_name == _NEGATIVE_SLICE]
    clean = [(case, docs) for case, docs in answerable if case.slice_name == _CLEAN_SLICE]
    noisy = [(case, docs) for case, docs in answerable if case.slice_name == _NOISY_SLICE]
    hard = [(case, docs) for case, docs in answerable if case.slice_name == _HARD_SLICE]
    oos_pol = [
        (case, docs) for case, docs in hard if case.expected_doc_ids == (_OOS_INTENT_DOC_ID,)
    ]
    cross_doc = [(case, docs) for case, docs in hard if len(case.expected_doc_ids) > 1]

    abstained_neg = sum(1 for _, docs in negative if not docs)
    neg_count = len(negative)
    neg_abst_rate = (abstained_neg / neg_count) if neg_count else 0.0
    return RetrievalModeMetrics(
        mode_name=mode_name,
        rerank_weight=rerank_weight,
        answerable_count=len(answerable),
        recall_at_1=_mean_recall(answerable, cutoff=1),
        recall_at_3=_mean_recall(answerable, cutoff=DEFAULT_TOP_K_DOCS),
        mrr_at_3=_mean_mrr(answerable),
        clean_recall_at_3=_mean_recall(clean, cutoff=DEFAULT_TOP_K_DOCS),
        noisy_recall_at_3=_mean_recall(noisy, cutoff=DEFAULT_TOP_K_DOCS),
        hard_recall_at_3=_mean_recall(hard, cutoff=DEFAULT_TOP_K_DOCS),
        oos_intent_recall_at_3=_mean_recall(oos_pol, cutoff=DEFAULT_TOP_K_DOCS),
        cross_doc_recall_at_3=_mean_recall(cross_doc, cutoff=DEFAULT_TOP_K_DOCS),
        negative_count=neg_count,
        negative_abstention_rate=neg_abst_rate,
        negative_false_match_rate=1.0 - neg_abst_rate if neg_count else 0.0,
        latency_p50_ms=latency[0],
        latency_p95_ms=latency[1],
        per_doc_recall_at_3=_compute_per_doc_breakdown(suite.kb_documents, answerable),
    )


def _mean_recall(
    pairs: Sequence[tuple[RetrievalCase, tuple[str, ...]]],
    *,
    cutoff: int,
) -> float:
    if not pairs:
        return 0.0
    total = sum(compute_query_recall(docs[:cutoff], case.expected_doc_ids) for case, docs in pairs)
    return total / len(pairs)


def _mean_mrr(pairs: Sequence[tuple[RetrievalCase, tuple[str, ...]]]) -> float:
    if not pairs:
        return 0.0
    total = sum(compute_query_reciprocal_rank(docs, case.expected_doc_ids) for case, docs in pairs)
    return total / len(pairs)


def _compute_per_doc_breakdown(
    kb_documents: Sequence[KbDocumentRecord],
    answerable: Sequence[tuple[RetrievalCase, tuple[str, ...]]],
) -> tuple[PerDocRetrievalMetric, ...]:
    doc_ids = sorted({doc.document_id for doc in kb_documents})
    metrics: list[PerDocRetrievalMetric] = []
    for doc_id in doc_ids:
        relevant = [(case, docs) for case, docs in answerable if doc_id in case.expected_doc_ids]
        count = len(relevant)
        if not count:
            metrics.append(PerDocRetrievalMetric(doc_id, 0, 0.0, 0.0, 0.0))
            continue
        r1 = sum(1 for _, docs in relevant if doc_id in docs[:1]) / count
        r3 = sum(1 for _, docs in relevant if doc_id in docs[:DEFAULT_TOP_K_DOCS]) / count
        mrr = sum(compute_query_reciprocal_rank(docs, (doc_id,)) for _, docs in relevant) / count
        metrics.append(PerDocRetrievalMetric(doc_id, count, r1, r3, mrr))
    return tuple(metrics)


def _evaluate_offline_lifecycle(
    suite: RetrievalBenchmarkSuite,
    *,
    index_builder: TextEmbeddingIndexPort,
    main_corpus: IndexedCorpusPort,
    classifier: IntentClassifierPort | None,
    labels: tuple[IntentName, ...],
    rerank_weight: float,
    run_config: RetrievalRunConfig,
) -> tuple[LifecycleFaultSummary, ...]:
    grouped: dict[str, list[LifecycleFaultCase]] = defaultdict(list)
    for case in suite.lifecycle_cases:
        grouped[case.fixture_id].append(case)

    passed_by_fault: dict[str, int] = defaultdict(int)
    total_by_fault: dict[str, int] = defaultdict(int)
    reason_by_fault: dict[str, str] = {}

    for fixture_id, fixture_cases in grouped.items():
        corpus = (
            main_corpus
            if fixture_id == "kb_v21_live"
            else index_builder.build_document_index(
                suite.lifecycle_fixtures[fixture_id],
                max_tokens=run_config.chunk_max_tokens,
                overlap_tokens=run_config.chunk_overlap_tokens,
            )
        )
        texts = [case.text for case in fixture_cases]
        matches_list = corpus.search_batch(
            texts,
            relevance_min_score=run_config.relevance_min_score,
            max_chunks_per_doc=run_config.max_chunks_per_doc,
        )
        signals = _predict_signals(texts, classifier, labels)
        for case, matches, signal in zip(fixture_cases, matches_list, signals, strict=True):
            assessed = rank_and_assess_matches(
                matches,
                as_of=case.as_of,
                top_intent=signal.top_intent,
                intent_probabilities=signal.probabilities,
                rerank_weight=rerank_weight,
                top_k=run_config.top_k,
            )
            reason_by_fault.setdefault(case.fault_type, case.expected_reason_code)
            total_by_fault[case.fault_type] += 1
            if assessed.reason_code == case.expected_reason_code:
                passed_by_fault[case.fault_type] += 1

    return tuple(
        LifecycleFaultSummary(
            fault_type=fault_type,
            expected_reason_code=reason_by_fault[fault_type],
            passed=passed_by_fault[fault_type],
            total=total_by_fault[fault_type],
            applicable=True,
        )
        for fault_type in ("expired", "missing", "conflicting")
        if total_by_fault[fault_type] > 0
    )


def _evaluate_http_lifecycle(
    suite: RetrievalBenchmarkSuite,
    *,
    endpoint: AnalysisEndpointPort,
) -> tuple[LifecycleFaultSummary, ...]:
    passed_by_fault: dict[str, int] = defaultdict(int)
    total_by_fault: dict[str, int] = defaultdict(int)
    reason_by_fault: dict[str, str] = {}
    skipped_totals: dict[str, int] = defaultdict(int)

    for case in suite.lifecycle_cases:
        reason_by_fault.setdefault(case.fault_type, case.expected_reason_code)
        if case.fixture_id != "kb_v21_live":
            skipped_totals[case.fault_type] += 1
            continue
        outcome = endpoint.analyze(case.text, as_of_iso=case.as_of.isoformat())
        total_by_fault[case.fault_type] += 1
        if case.expected_reason_code in outcome.reason_codes:
            passed_by_fault[case.fault_type] += 1

    summaries: list[LifecycleFaultSummary] = []
    for fault_type in ("expired", "missing", "conflicting"):
        live_total = total_by_fault[fault_type]
        skip_total = skipped_totals[fault_type]
        if live_total > 0:
            summaries.append(
                LifecycleFaultSummary(
                    fault_type=fault_type,
                    expected_reason_code=reason_by_fault[fault_type],
                    passed=passed_by_fault[fault_type],
                    total=live_total,
                    applicable=True,
                )
            )
        elif skip_total > 0:
            summaries.append(
                LifecycleFaultSummary(
                    fault_type=fault_type,
                    expected_reason_code=reason_by_fault[fault_type],
                    passed=0,
                    total=skip_total,
                    applicable=False,
                )
            )
    return tuple(summaries)


def _serialize_mode(mode: RetrievalModeMetrics) -> dict[str, JsonValue]:
    return {
        "mode_name": mode.mode_name,
        "rerank_weight": mode.rerank_weight,
        "answerable_count": mode.answerable_count,
        "recall_at_1": mode.recall_at_1,
        "recall_at_3": mode.recall_at_3,
        "mrr_at_3": mode.mrr_at_3,
        "clean_recall_at_3": mode.clean_recall_at_3,
        "noisy_recall_at_3": mode.noisy_recall_at_3,
        "hard_recall_at_3": mode.hard_recall_at_3,
        "oos_intent_recall_at_3": mode.oos_intent_recall_at_3,
        "cross_doc_recall_at_3": mode.cross_doc_recall_at_3,
        "negative_count": mode.negative_count,
        "negative_abstention_rate": mode.negative_abstention_rate,
        "negative_false_match_rate": mode.negative_false_match_rate,
        "latency_p50_ms": mode.latency_p50_ms,
        "latency_p95_ms": mode.latency_p95_ms,
        "per_doc": [
            {
                "document_id": doc_metric.document_id,
                "query_count": doc_metric.query_count,
                "recall_at_1": doc_metric.recall_at_1,
                "recall_at_3": doc_metric.recall_at_3,
                "mrr_at_3": doc_metric.mrr_at_3,
            }
            for doc_metric in mode.per_doc_recall_at_3
        ],
    }
