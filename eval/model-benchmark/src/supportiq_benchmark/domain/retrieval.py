"""Pure retrieval evaluation domain models, chunking, assessment, and NFR-03 metrics."""

import re
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from supportiq_benchmark.domain.table_renderer import format_table

__all__ = (
    "CONFLICTING_SOURCES",
    "DEFAULT_CHUNK_MAX_TOKENS",
    "DEFAULT_CHUNK_OVERLAP_TOKENS",
    "DEFAULT_ENCODER_MAX_LENGTH",
    "DEFAULT_MAX_CHUNKS_PER_DOC",
    "DEFAULT_QUERY_PREFIX",
    "DEFAULT_RELEVANCE_MIN_SCORE",
    "DEFAULT_RERANK_WEIGHT",
    "DEFAULT_TOP_K_DOCS",
    "NFR03_TARGET_RECALL_AT_3",
    "NO_VALID_DOCUMENT",
    "ONLY_EXPIRED_DOCUMENTS",
    "AssessedRetrieval",
    "DocumentValidityStatus",
    "KbChunk",
    "KbDocumentRecord",
    "LifecycleFaultCase",
    "LifecycleFaultSummary",
    "PerDocRetrievalMetric",
    "RankedDocumentVersion",
    "RawDocumentMatch",
    "RetrievalBenchmarkReport",
    "RetrievalBenchmarkSuite",
    "RetrievalCase",
    "RetrievalModeMetrics",
    "TokenSpanFn",
    "chunk_kb_document",
    "compute_query_recall",
    "compute_query_reciprocal_rank",
    "normalize_overlap_text",
    "rank_and_assess_matches",
    "render_retrieval_terminal_report",
)

DEFAULT_QUERY_PREFIX = "Represent this sentence for searching relevant passages: "
DEFAULT_ENCODER_MAX_LENGTH = 512
DEFAULT_CHUNK_MAX_TOKENS = 480
DEFAULT_CHUNK_OVERLAP_TOKENS = 40
DEFAULT_RELEVANCE_MIN_SCORE = 0.55
DEFAULT_RERANK_WEIGHT = 0.15
DEFAULT_TOP_K_DOCS = 3
DEFAULT_MAX_CHUNKS_PER_DOC = 2
NFR03_TARGET_RECALL_AT_3 = 0.80

NO_VALID_DOCUMENT = "no_valid_document"
ONLY_EXPIRED_DOCUMENTS = "only_expired_documents"
CONFLICTING_SOURCES = "conflicting_sources"

_MIN_PASSAGE_TOKENS = 50
_TITLE_EXTRA_TOKENS = 2
_PERCENT_SCALE = 100.0
_MODE_NUMERIC_START = 2
_MODE_COL_COUNT = 13
_PERDOC_NUMERIC_START = 1
_PERDOC_COL_COUNT = 6
_LIFECYCLE_NUMERIC_START = 2
_LIFECYCLE_COL_COUNT = 5
_WHITESPACE_RE = re.compile(r"\s+")
_EDGE_PUNCT_RE = re.compile(r"[^\w\[\]]+", re.ASCII)

type TokenSpanFn = Callable[[str], Sequence[tuple[int, int]]]


class DocumentValidityStatus(StrEnum):
    """Validity classification of a retrieved KB document version at `as_of`."""

    VALID = "valid"
    EXPIRED = "expired"
    CONFLICTING = "conflicting"


@dataclass(frozen=True, slots=True)
class KbDocumentRecord:
    """Single KB document version record with effective window and supported intents."""

    document_id: str
    version: str
    title: str
    body: str
    policy_key: str
    effective_start_at: datetime
    effective_end_at: datetime | None
    supported_intents: frozenset[str]


@dataclass(frozen=True, slots=True)
class KbChunk:
    """Passaged chunk combining a KB document title and snippet for embedding."""

    document: KbDocumentRecord
    ordinal: int
    snippet: str
    text: str


@dataclass(frozen=True, slots=True)
class RawDocumentMatch:
    """Content-only retrieval match before temporal validity filtering and reranking."""

    document: KbDocumentRecord
    score: float
    snippets: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class RankedDocumentVersion:
    """Retrieved document version annotated with validity and optional intent-reranked score."""

    document: KbDocumentRecord
    validity: DocumentValidityStatus
    score: float
    snippets: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class AssessedRetrieval:
    """Post-validity, post-reranking retrieval outcome for a single customer query."""

    documents: tuple[RankedDocumentVersion, ...]
    reason_code: str | None
    disagreement: bool

    def valid_doc_ids(self) -> tuple[str, ...]:
        """Return ordered unique valid document IDs eligible for citation."""
        seen: list[str] = []
        for ranked in self.documents:
            if (
                ranked.validity is DocumentValidityStatus.VALID
                and ranked.document.document_id not in seen
            ):
                seen.append(ranked.document.document_id)
        return tuple(seen)


@dataclass(frozen=True, slots=True)
class RetrievalCase:
    """Single answerable or negative NFR-03 retrieval evaluation query."""

    case_id: str
    slice_name: str
    text: str
    expected_doc_ids: tuple[str, ...]
    as_of: datetime
    topic: str


@dataclass(frozen=True, slots=True)
class LifecycleFaultCase:
    """Single NFR-03 lifecycle validity / conflict detection case."""

    case_id: str
    fault_type: str
    fixture_id: str
    as_of: datetime
    text: str
    expected_reason_code: str
    expected_doc_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class RetrievalBenchmarkSuite:
    """Verified retrieval benchmark corpus, KB documents, queries, and fault fixtures."""

    name: str
    kb_documents: tuple[KbDocumentRecord, ...]
    cases: tuple[RetrievalCase, ...]
    lifecycle_cases: tuple[LifecycleFaultCase, ...]
    lifecycle_fixtures: Mapping[str, tuple[KbDocumentRecord, ...]]


@dataclass(frozen=True, slots=True)
class PerDocRetrievalMetric:
    """Per-policy-document retrieval accuracy breakdown."""

    document_id: str
    query_count: int
    recall_at_1: float
    recall_at_3: float
    mrr_at_3: float


@dataclass(frozen=True, slots=True)
class RetrievalModeMetrics:
    """Aggregated NFR-03 retrieval quality metrics for one configuration (e.g. lambda)."""

    mode_name: str
    rerank_weight: float
    answerable_count: int
    recall_at_1: float
    recall_at_3: float
    mrr_at_3: float
    clean_recall_at_3: float
    noisy_recall_at_3: float
    hard_recall_at_3: float
    oos_intent_recall_at_3: float
    cross_doc_recall_at_3: float
    negative_count: int
    negative_abstention_rate: float
    negative_false_match_rate: float
    latency_p50_ms: float | None
    latency_p95_ms: float | None
    per_doc_recall_at_3: tuple[PerDocRetrievalMetric, ...]


@dataclass(frozen=True, slots=True)
class LifecycleFaultSummary:
    """Pass/total summary for one NFR-03 source lifecycle fault category."""

    fault_type: str
    expected_reason_code: str
    passed: int
    total: int
    applicable: bool = True


@dataclass(frozen=True, slots=True)
class RetrievalBenchmarkReport:
    """Complete NFR-03 retrieval evaluation outputs ready for rendering and export."""

    dataset_name: str
    encoder_name: str
    intent_model_name: str | None
    relevance_min_score: float
    top_k: int
    mode_metrics: tuple[RetrievalModeMetrics, ...]
    lifecycle_summaries: tuple[LifecycleFaultSummary, ...]
    rendered_report: str


def normalize_overlap_text(text: str) -> str:
    """Canonicalize query text for `DATA-25` leakage / duplicate checks."""
    lowered = text.strip().lower()
    stripped = _EDGE_PUNCT_RE.sub(" ", lowered)
    return _WHITESPACE_RE.sub(" ", stripped).strip()


def chunk_kb_document(
    document: KbDocumentRecord,
    token_spans: TokenSpanFn,
    *,
    max_tokens: int = DEFAULT_CHUNK_MAX_TOKENS,
    overlap_tokens: int = DEFAULT_CHUNK_OVERLAP_TOKENS,
) -> tuple[KbChunk, ...]:
    """Slice one KB document into overlapping passages matching `ai-service` indexing."""
    title = document.title.strip()
    passage_tokens = max(
        _MIN_PASSAGE_TOKENS,
        max_tokens - len(token_spans(title)) - _TITLE_EXTRA_TOKENS,
    )
    spans = token_spans(document.body)
    if not spans:
        return (
            KbChunk(
                document=document,
                ordinal=0,
                snippet=document.body,
                text=f"{title}\n{document.body}",
            ),
        )
    step = max(1, passage_tokens - overlap_tokens)
    chunks: list[KbChunk] = []
    first = 0
    while True:
        window = spans[first : first + passage_tokens]
        snippet = document.body[window[0][0] : window[-1][1]]
        chunks.append(
            KbChunk(
                document=document,
                ordinal=len(chunks),
                snippet=snippet,
                text=f"{title}\n{snippet}",
            )
        )
        if first + passage_tokens >= len(spans):
            return tuple(chunks)
        first += step


def rank_and_assess_matches(
    matches: Sequence[RawDocumentMatch],
    *,
    as_of: datetime,
    top_intent: str | None,
    intent_probabilities: Mapping[str, float],
    rerank_weight: float,
    top_k: int = DEFAULT_TOP_K_DOCS,
) -> AssessedRetrieval:
    """Evaluate validity at `as_of`, apply `lambda * P(intent)` reranking, and truncate."""
    started = [match for match in matches if match.document.effective_start_at <= as_of]
    active_docs = [match.document for match in started if _is_in_effect(match.document, as_of)]
    active_key_counts = Counter(doc.policy_key for doc in active_docs)

    ranked_versions = [
        RankedDocumentVersion(
            document=match.document,
            validity=_document_validity(match.document, as_of, active_key_counts),
            score=match.score + rerank_weight * _intent_mass(match.document, intent_probabilities),
            snippets=match.snippets,
        )
        for match in started
    ]
    top_docs = tuple(
        sorted(
            ranked_versions,
            key=lambda entry: (entry.validity is DocumentValidityStatus.EXPIRED, -entry.score),
        )[:top_k]
    )
    reason_code = _reason_code_for_docs(top_docs)
    disagreement = bool(top_docs) and (
        top_intent is None
        or not any(top_intent in version.document.supported_intents for version in top_docs)
    )
    return AssessedRetrieval(documents=top_docs, reason_code=reason_code, disagreement=disagreement)


def compute_query_recall(
    predicted_doc_ids: Sequence[str],
    expected_doc_ids: Sequence[str],
) -> float:
    """Return fraction of expected unique document IDs retrieved within cutoff `k`."""
    expected = frozenset(expected_doc_ids)
    if not expected:
        return 1.0 if not predicted_doc_ids else 0.0
    hits = len(frozenset(predicted_doc_ids) & expected)
    return hits / len(expected)


def compute_query_reciprocal_rank(
    predicted_doc_ids: Sequence[str],
    expected_doc_ids: Sequence[str],
) -> float:
    """Return reciprocal rank `1 / rank` of the first expected doc, or `0.0`."""
    expected = frozenset(expected_doc_ids)
    for idx, doc_id in enumerate(predicted_doc_ids):
        if doc_id in expected:
            return 1.0 / (idx + 1)
    return 0.0


def render_retrieval_terminal_report(
    suite: RetrievalBenchmarkSuite,
    *,
    encoder_name: str,
    intent_model_name: str | None,
    relevance_min_score: float,
    top_k: int,
    mode_metrics: Sequence[RetrievalModeMetrics],
    lifecycle_summaries: Sequence[LifecycleFaultSummary],
) -> str:
    """Render concise NFR-03 retrieval, per-document, and lifecycle evaluation tables."""
    header = (
        f"SupportIQ NFR-03 Retrieval Evaluation | Dataset: {suite.name} "
        f"(kb={len(suite.kb_documents)}, cases={len(suite.cases)}, "
        f"lifecycle={len(suite.lifecycle_cases)}) | Encoder={encoder_name} | "
        f"Rerank={intent_model_name or 'None'} | "
        f"min_score={relevance_min_score:.2f} | top_k={top_k}"
    )
    sections = [
        header,
        "",
        "Table A: NFR-03 Retrieval Quality & Intent-Rerank Ablation",
        _render_mode_table(mode_metrics),
        "",
        "Table B: Per-Document Recall@3 Breakdown",
        _render_per_doc_table(mode_metrics),
        "",
        "Table C: NFR-03 Source Lifecycle & Validity Checks",
        _render_lifecycle_table(lifecycle_summaries),
    ]
    return "\n".join(sections).rstrip() + "\n"


def _is_in_effect(document: KbDocumentRecord, as_of: datetime) -> bool:
    end = document.effective_end_at
    return document.effective_start_at <= as_of and (end is None or as_of < end)


def _document_validity(
    document: KbDocumentRecord,
    as_of: datetime,
    active_key_counts: Counter[str],
) -> DocumentValidityStatus:
    if not _is_in_effect(document, as_of):
        return DocumentValidityStatus.EXPIRED
    if active_key_counts[document.policy_key] > 1:
        return DocumentValidityStatus.CONFLICTING
    return DocumentValidityStatus.VALID


def _intent_mass(document: KbDocumentRecord, probabilities: Mapping[str, float]) -> float:
    return sum(probabilities.get(intent, 0.0) for intent in document.supported_intents)


def _reason_code_for_docs(documents: tuple[RankedDocumentVersion, ...]) -> str | None:
    validities = {entry.validity for entry in documents}
    if DocumentValidityStatus.CONFLICTING in validities:
        return CONFLICTING_SOURCES
    if DocumentValidityStatus.VALID in validities:
        return None
    if DocumentValidityStatus.EXPIRED in validities:
        return ONLY_EXPIRED_DOCUMENTS
    return NO_VALID_DOCUMENT


def _render_mode_table(mode_metrics: Sequence[RetrievalModeMetrics]) -> str:
    headers = (
        "Mode",
        "Lambda",
        "R@1",
        "R@3",
        "MRR@3",
        "Clean",
        "Noisy",
        "Hard",
        "OOS-POL",
        "CrossDoc",
        "NegAbst",
        "p50(ms)",
        "p95(ms)",
    )
    rows = [
        (
            mode.mode_name,
            f"{mode.rerank_weight:.2f}",
            f"{mode.recall_at_1:.4f}",
            f"{mode.recall_at_3:.4f}",
            f"{mode.mrr_at_3:.4f}",
            f"{mode.clean_recall_at_3:.4f}",
            f"{mode.noisy_recall_at_3:.4f}",
            f"{mode.hard_recall_at_3:.4f}",
            f"{mode.oos_intent_recall_at_3:.4f}",
            f"{mode.cross_doc_recall_at_3:.4f}",
            f"{mode.negative_abstention_rate * _PERCENT_SCALE:.1f}%",
            "N/A" if mode.latency_p50_ms is None else f"{mode.latency_p50_ms:.2f}",
            "N/A" if mode.latency_p95_ms is None else f"{mode.latency_p95_ms:.2f}",
        )
        for mode in mode_metrics
    ]
    return format_table(
        headers,
        rows,
        right_align_indices=frozenset(range(_MODE_NUMERIC_START, _MODE_COL_COUNT)),
    )


def _render_per_doc_table(mode_metrics: Sequence[RetrievalModeMetrics]) -> str:
    primary = mode_metrics[-1]
    headers = ("Document ID", "Queries", "R@1", "R@3", "MRR@3", "Status")
    rows = [
        (
            metric.document_id,
            str(metric.query_count),
            f"{metric.recall_at_1:.4f}",
            f"{metric.recall_at_3:.4f}",
            f"{metric.mrr_at_3:.4f}",
            "PASS" if metric.recall_at_3 >= NFR03_TARGET_RECALL_AT_3 else "BELOW_TARGET",
        )
        for metric in primary.per_doc_recall_at_3
    ]
    return format_table(
        headers,
        rows,
        right_align_indices=frozenset(range(_PERDOC_NUMERIC_START, _PERDOC_COL_COUNT - 1)),
    )


def _render_lifecycle_table(summaries: Sequence[LifecycleFaultSummary]) -> str:
    headers = ("Fault Type", "Expected Reason Code", "Passed", "Total", "Rate", "Status")
    rows = [_lifecycle_row(summary) for summary in summaries]
    return format_table(
        headers,
        rows,
        right_align_indices=frozenset(range(_LIFECYCLE_NUMERIC_START, _LIFECYCLE_COL_COUNT)),
    )


def _lifecycle_row(summary: LifecycleFaultSummary) -> tuple[str, ...]:
    if not summary.applicable:
        return (
            summary.fault_type,
            summary.expected_reason_code,
            "-",
            str(summary.total),
            "N/A",
            "SKIPPED_IMMUTABLE_LIVE_KB",
        )
    rate = (summary.passed / summary.total * _PERCENT_SCALE) if summary.total else 0.0
    status = "PASS" if summary.passed == summary.total and summary.total > 0 else "FAIL"
    return (
        summary.fault_type,
        summary.expected_reason_code,
        str(summary.passed),
        str(summary.total),
        f"{rate:.1f}%",
        status,
    )
