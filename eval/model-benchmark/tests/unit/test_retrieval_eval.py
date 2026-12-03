"""Offline unit tests for NFR-03 retrieval evaluation and the 1,000-case benchmark."""

import json
import shutil
from collections import Counter
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import pytest

from supportiq_benchmark.adapters import (
    HttpAnalysisEndpointAdapter,
    freeze_retrieval_v1_manifest,
    load_canonical_labels,
    load_retrieval_reference,
    load_retrieval_v1_suite,
)
from supportiq_benchmark.application import (
    RetrievalRunConfig,
    evaluate_retrieval_http,
    evaluate_retrieval_offline,
    serialize_retrieval_report,
)
from supportiq_benchmark.composition_root import retrieval_main
from supportiq_benchmark.domain import (
    CONFLICTING_SOURCES,
    NO_VALID_DOCUMENT,
    ONLY_EXPIRED_DOCUMENTS,
    IntentName,
    KbDocumentRecord,
    LifecycleFaultCase,
    LifecycleFaultSummary,
    ModelPrediction,
    ModelProvenanceKind,
    ModelSpec,
    RawDocumentMatch,
    RetrievalBenchmarkSuite,
    RetrievalCase,
    ScoreKind,
    chunk_kb_document,
    compute_query_recall,
    rank_and_assess_matches,
)
from supportiq_benchmark.domain.ports import (
    HttpAnalysisOutcome,
    IndexedCorpusPort,
    TimedMatchOutcome,
)
from supportiq_benchmark.errors import (
    BenchmarkConfigError,
    BenchmarkIntegrityError,
    ChecksumMismatchError,
)

_EXPECTED_KB_DOCS = 14
_EXPECTED_CASES_TOTAL = 850
_EXPECTED_LIFECYCLE_TOTAL = 150
_EXPECTED_BENCHMARK_TOTAL = 1000
_EXPECTED_CLEAN_PER_DOC = 25
_EXPECTED_CLEAN_COUNT = 350
_EXPECTED_NOISY_COUNT = 150
_EXPECTED_HARD_COUNT = 200
_EXPECTED_NEGATIVE_COUNT = 150
_EXPECTED_FAULT_BUCKET = 50
_CHUNK_TEST_MAX_TOKENS = 60
_CHUNK_TEST_OVERLAP = 10
_WORDS_FOR_CHUNK_TEST = 90
_MIN_EXPECTED_CHUNKS = 2
_RERANK_WEIGHT = 0.15
_HALF_RECALL = 0.5
_FULL_RECALL = 1.0
_ZERO_RECALL = 0.0
_MATCH_HIGH_SCORE = 0.78
_MATCH_LOWER_SCORE = 0.72
_SINGLE_QUERY_MS = 2.5
_CLI_ERROR_EXIT = 2
_FAKE_PROB_HIGH = 0.90
_FAKE_PROB_LOW = 0.01
_REPO_ROOT = Path(__file__).resolve().parents[4]


class _FakeIndexedCorpus:
    def __init__(self, docs: Sequence[KbDocumentRecord]) -> None:
        self._docs = tuple(docs)

    def search_batch(
        self,
        queries: Sequence[str],
        *,
        relevance_min_score: float,
        max_chunks_per_doc: int,
    ) -> tuple[tuple[RawDocumentMatch, ...], ...]:
        _ = (relevance_min_score, max_chunks_per_doc)
        return tuple(self._match_one(query) for query in queries)

    def search_timed(
        self,
        query: str,
        *,
        relevance_min_score: float,
        max_chunks_per_doc: int,
    ) -> TimedMatchOutcome:
        _ = (relevance_min_score, max_chunks_per_doc)
        return TimedMatchOutcome(matches=self._match_one(query), elapsed_ms=_SINGLE_QUERY_MS)

    def _match_one(self, query: str) -> tuple[RawDocumentMatch, ...]:
        if not self._docs or "unanswerable" in query or "missing_topic" in query:
            return ()
        lowered = query.lower()
        scored = [
            RawDocumentMatch(
                document=doc,
                score=(
                    _MATCH_HIGH_SCORE if doc.document_id.lower() in lowered else _MATCH_LOWER_SCORE
                ),
                snippets=(doc.body,),
            )
            for doc in self._docs
        ]
        return tuple(sorted(scored, key=lambda match: -match.score))


class _FakeIndexBuilder:
    @property
    def encoder_name(self) -> str:
        return "fake/bge-encoder"

    def build_document_index(
        self,
        documents: Sequence[KbDocumentRecord],
        *,
        max_tokens: int,
        overlap_tokens: int,
    ) -> IndexedCorpusPort:
        _ = (max_tokens, overlap_tokens)
        return _FakeIndexedCorpus(documents)


class _FakeIntentClassifier:
    @property
    def score_kind(self) -> ScoreKind:
        return ScoreKind.PROBABILITIES

    def classify_batch(
        self,
        messages: Sequence[str],
        labels: tuple[IntentName, ...],
    ) -> tuple[ModelPrediction, ...]:
        return tuple(_predict_fake_intent(message, labels) for message in messages)


class _FakeHttpEndpoint:
    def analyze(self, message: str, *, as_of_iso: str) -> HttpAnalysisOutcome:
        if as_of_iso.startswith("2027-"):
            return HttpAnalysisOutcome(
                valid_doc_ids=(),
                reason_codes=(ONLY_EXPIRED_DOCUMENTS,),
                elapsed_ms=_SINGLE_QUERY_MS,
            )
        if as_of_iso.startswith("2025-"):
            return HttpAnalysisOutcome(
                valid_doc_ids=(),
                reason_codes=(NO_VALID_DOCUMENT,),
                elapsed_ms=_SINGLE_QUERY_MS,
            )
        if "unanswerable" in message:
            return HttpAnalysisOutcome(
                valid_doc_ids=(),
                reason_codes=(NO_VALID_DOCUMENT,),
                elapsed_ms=_SINGLE_QUERY_MS,
            )
        return HttpAnalysisOutcome(
            valid_doc_ids=("POL-RET-001", "POL-REFUND-001"),
            reason_codes=(),
            elapsed_ms=_SINGLE_QUERY_MS,
        )


def test_committed_retrieval_v1_dataset_integrity_and_zero_overlap() -> None:
    suite = load_retrieval_v1_suite(
        _REPO_ROOT,
        verify_manifest=False,
        verify_no_intent_overlap=True,
    )
    assert len(suite.kb_documents) == _EXPECTED_KB_DOCS
    assert len(suite.cases) == _EXPECTED_CASES_TOTAL
    assert len(suite.lifecycle_cases) == _EXPECTED_LIFECYCLE_TOTAL
    assert len(suite.cases) + len(suite.lifecycle_cases) == _EXPECTED_BENCHMARK_TOTAL
    _assert_committed_slice_counts(suite)


def test_manifest_freeze_and_checksum_mismatch_rejected(tmp_path: Path) -> None:
    _copy_retrieval_fixture_tree(_REPO_ROOT, tmp_path)
    manifest_path = tmp_path / "data" / "benchmarks" / "retrieval" / "v1" / "manifest.json"
    raw_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert isinstance(raw_manifest, dict)
    manifest = dict(cast("dict[str, object]", raw_manifest))
    manifest["checksum_status"] = "unfrozen"
    manifest["files"] = {}
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    with pytest.raises(BenchmarkIntegrityError):
        load_retrieval_v1_suite(tmp_path, verify_manifest=True, verify_no_intent_overlap=False)

    freeze_retrieval_v1_manifest(tmp_path)
    loaded = load_retrieval_v1_suite(tmp_path, verify_manifest=True, verify_no_intent_overlap=False)
    assert len(loaded.cases) == _EXPECTED_CASES_TOTAL

    cases_file = tmp_path / "data" / "benchmarks" / "retrieval" / "v1" / "cases.jsonl"
    cases_file.write_text(cases_file.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    with pytest.raises(ChecksumMismatchError):
        load_retrieval_v1_suite(tmp_path, verify_manifest=True, verify_no_intent_overlap=False)


def test_chunk_kb_document_splits_long_body_with_overlap() -> None:
    doc = _make_doc(
        "POL-RET-001",
        body=" ".join(f"word{idx}" for idx in range(_WORDS_FOR_CHUNK_TEST)),
    )
    chunks = chunk_kb_document(
        doc,
        _whitespace_token_spans,
        max_tokens=_CHUNK_TEST_MAX_TOKENS,
        overlap_tokens=_CHUNK_TEST_OVERLAP,
    )
    assert len(chunks) >= _MIN_EXPECTED_CHUNKS
    assert chunks[0].text.startswith(f"{doc.title}\n")
    assert chunks[0].snippet in doc.body
    assert chunks[1].snippet in doc.body


def test_rank_and_assess_validity_conflicts_and_rerank() -> None:
    doc_ret = _make_doc("POL-RET-001", policy_key="return_window", intents={"return_policy"})
    doc_ref = _make_doc("POL-REFUND-002", policy_key="refund_timeline", intents={"refund_status"})
    matches = (
        RawDocumentMatch(document=doc_ret, score=_MATCH_HIGH_SCORE, snippets=(doc_ret.body,)),
        RawDocumentMatch(document=doc_ref, score=_MATCH_LOWER_SCORE, snippets=(doc_ref.body,)),
    )

    reranked = rank_and_assess_matches(
        matches,
        as_of=datetime(2026, 6, 15, tzinfo=UTC),
        top_intent="refund_status",
        intent_probabilities={"refund_status": _FAKE_PROB_HIGH, "return_policy": _FAKE_PROB_LOW},
        rerank_weight=_RERANK_WEIGHT,
    )
    assert reranked.reason_code is None
    assert reranked.valid_doc_ids() == ("POL-REFUND-002", "POL-RET-001")

    expired = rank_and_assess_matches(
        matches,
        as_of=datetime(2027, 2, 1, tzinfo=UTC),
        top_intent="return_policy",
        intent_probabilities={},
        rerank_weight=0.0,
    )
    assert expired.reason_code == ONLY_EXPIRED_DOCUMENTS
    assert expired.valid_doc_ids() == ()

    pre_start = rank_and_assess_matches(
        matches,
        as_of=datetime(2025, 11, 1, tzinfo=UTC),
        top_intent="return_policy",
        intent_probabilities={},
        rerank_weight=0.0,
    )
    assert pre_start.reason_code == NO_VALID_DOCUMENT

    conflict_doc = _make_doc("POL-RET-001", version="2.2", policy_key="return_window")
    conflicting = rank_and_assess_matches(
        (
            RawDocumentMatch(document=doc_ret, score=_MATCH_HIGH_SCORE, snippets=(doc_ret.body,)),
            RawDocumentMatch(
                document=conflict_doc,
                score=_MATCH_LOWER_SCORE,
                snippets=(conflict_doc.body,),
            ),
        ),
        as_of=datetime(2026, 6, 15, tzinfo=UTC),
        top_intent="return_policy",
        intent_probabilities={},
        rerank_weight=0.0,
    )
    assert conflicting.reason_code == CONFLICTING_SOURCES
    assert conflicting.valid_doc_ids() == ()


def test_query_recall_handles_multi_doc_fractions() -> None:
    assert compute_query_recall(("POL-RET-001",), ("POL-RET-001", "POL-REFUND-001")) == _HALF_RECALL
    assert (
        compute_query_recall(("POL-RET-001", "POL-REFUND-001"), ("POL-RET-001", "POL-REFUND-001"))
        == _FULL_RECALL
    )
    assert compute_query_recall(("POL-PAY-001",), ("POL-RET-001",)) == _ZERO_RECALL


def test_evaluate_retrieval_offline_and_summary_export(tmp_path: Path) -> None:
    suite = _build_synthetic_suite()
    labels = load_canonical_labels(_REPO_ROOT)
    spec = ModelSpec("fit3-v19", "Fit3 (fit3-v19)", ModelProvenanceKind.DOMAIN_AND_OOD_REFINED)
    report = evaluate_retrieval_offline(
        suite,
        index_builder=_FakeIndexBuilder(),
        classifier_spec=spec,
        classifier=_FakeIntentClassifier(),
        labels=labels,
        run_config=RetrievalRunConfig(cpu_threads=1),
    )

    assert len(report.mode_metrics) == _MIN_EXPECTED_CHUNKS
    assert report.mode_metrics[1].recall_at_3 == _FULL_RECALL
    assert report.mode_metrics[1].negative_abstention_rate == _FULL_RECALL
    assert "Table A: NFR-03 Retrieval Quality" in report.rendered_report
    assert "Table C: NFR-03 Source Lifecycle" in report.rendered_report
    _assert_lifecycle_all_passed(report.lifecycle_summaries)

    summary_path = tmp_path / "retrieval_summary.json"
    summary_path.write_text(
        json.dumps(serialize_retrieval_report(report), indent=2),
        encoding="utf-8",
    )
    ref_summary = load_retrieval_reference(summary_path)
    assert ref_summary.passed_target is True
    assert ref_summary.lifecycle_passed == len(report.lifecycle_summaries)
    assert ref_summary.lifecycle_total == len(report.lifecycle_summaries)


def test_evaluate_retrieval_http_mode_and_immutable_skips() -> None:
    suite = _build_synthetic_suite()
    report = evaluate_retrieval_http(
        suite,
        endpoint=_FakeHttpEndpoint(),
        endpoint_label="http://127.0.0.1:8001",
        run_config=RetrievalRunConfig(cpu_threads=1),
    )
    assert len(report.mode_metrics) == 1
    assert report.mode_metrics[0].recall_at_3 == _FULL_RECALL
    assert "SKIPPED_IMMUTABLE_LIVE_KB" in report.rendered_report


def test_retrieval_cli_fails_honestly_when_offline_encoder_missing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    exit_code = retrieval_main(
        [
            "--repo-root",
            str(_REPO_ROOT),
            "--offline",
            "--allow-unfrozen",
            "--no-rerank",
            "--encoder-path",
            str(tmp_path / "missing-bge"),
        ]
    )
    captured = capsys.readouterr()
    assert exit_code == _CLI_ERROR_EXIT
    assert "BAAI/bge-small-en-v1.5" in captured.err


def test_http_adapter_validation_errors() -> None:
    with pytest.raises(BenchmarkConfigError):
        HttpAnalysisEndpointAdapter("ftp://invalid-host", "secret-token")
    with pytest.raises(BenchmarkConfigError):
        HttpAnalysisEndpointAdapter("http://127.0.0.1:8001", "   ")


def _assert_committed_slice_counts(suite: RetrievalBenchmarkSuite) -> None:
    slice_counts = Counter(case.slice_name for case in suite.cases)
    assert slice_counts["answerable_clean"] == _EXPECTED_CLEAN_COUNT
    assert slice_counts["answerable_noisy"] == _EXPECTED_NOISY_COUNT
    assert slice_counts["answerable_hard_or_cross_doc"] == _EXPECTED_HARD_COUNT
    assert slice_counts["negative_unanswerable"] == _EXPECTED_NEGATIVE_COUNT

    clean_per_doc = Counter(
        case.expected_doc_ids[0] for case in suite.cases if case.slice_name == "answerable_clean"
    )
    assert len(clean_per_doc) == _EXPECTED_KB_DOCS
    assert set(clean_per_doc.values()) == {_EXPECTED_CLEAN_PER_DOC}

    fault_counts = Counter(case.fault_type for case in suite.lifecycle_cases)
    assert fault_counts["expired"] == _EXPECTED_FAULT_BUCKET
    assert fault_counts["missing"] == _EXPECTED_FAULT_BUCKET
    assert fault_counts["conflicting"] == _EXPECTED_FAULT_BUCKET


def _copy_retrieval_fixture_tree(source_root: Path, dest_root: Path) -> None:
    src_kb = source_root / "data" / "raw" / "kb" / "v2.1" / "approved_kb.v2.1.json"
    dst_kb = dest_root / "data" / "raw" / "kb" / "v2.1" / "approved_kb.v2.1.json"
    dst_kb.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src_kb, dst_kb)

    src_ret = source_root / "data" / "benchmarks" / "retrieval" / "v1"
    dst_ret = dest_root / "data" / "benchmarks" / "retrieval" / "v1"
    shutil.copytree(src_ret, dst_ret)


def _whitespace_token_spans(text: str) -> tuple[tuple[int, int], ...]:
    spans: list[tuple[int, int]] = []
    pos = 0
    for token in text.split():
        start = text.index(token, pos)
        end = start + len(token)
        spans.append((start, end))
        pos = end
    return tuple(spans)


def _make_doc(
    doc_id: str,
    *,
    version: str = "2.1",
    policy_key: str = "return_window",
    body: str = "Demo Shop direct return window is 30 days.",
    intents: set[str] | None = None,
) -> KbDocumentRecord:
    return KbDocumentRecord(
        document_id=doc_id,
        version=version,
        title=f"Policy {doc_id}",
        body=body,
        policy_key=policy_key,
        effective_start_at=datetime(2026, 1, 1, tzinfo=UTC),
        effective_end_at=datetime(2026, 12, 31, 23, 59, 59, tzinfo=UTC),
        supported_intents=frozenset(intents or {"return_policy"}),
    )


def _predict_fake_intent(message: str, labels: tuple[IntentName, ...]) -> ModelPrediction:
    chosen = labels[0]
    lowered = message.lower()
    if ("refund" in lowered or "pol-refund" in lowered) and IntentName("refund_status") in labels:
        chosen = IntentName("refund_status")
    elif IntentName("return_policy") in labels:
        chosen = IntentName("return_policy")
    other_prob = (1.0 - _FAKE_PROB_HIGH) / max(1, len(labels) - 1)
    probs = tuple(_FAKE_PROB_HIGH if label == chosen else other_prob for label in labels)
    return ModelPrediction(chosen, probs, ScoreKind.PROBABILITIES)


def _build_synthetic_suite() -> RetrievalBenchmarkSuite:
    as_of_valid = datetime(2026, 6, 15, tzinfo=UTC)
    doc_ret = _make_doc("POL-RET-001", policy_key="return_window", intents={"return_policy"})
    doc_ref = _make_doc(
        "POL-REFUND-001",
        policy_key="refund_eligibility",
        intents={"refund_status"},
    )
    doc_conflict = _make_doc("POL-RET-001", version="2.2-conflict", policy_key="return_window")

    cases = (
        RetrievalCase(
            "r1",
            "answerable_clean",
            "Question for POL-RET-001",
            ("POL-RET-001",),
            as_of_valid,
            "clean",
        ),
        RetrievalCase(
            "r2",
            "answerable_noisy",
            "q 4 POL-REFUND-001",
            ("POL-REFUND-001",),
            as_of_valid,
            "noisy",
        ),
        RetrievalCase(
            "r3",
            "answerable_hard_or_cross_doc",
            "Need POL-RET-001 and POL-REFUND-001",
            ("POL-RET-001", "POL-REFUND-001"),
            as_of_valid,
            "cross",
        ),
        RetrievalCase(
            "r4",
            "negative_unanswerable",
            "Completely unanswerable weather topic",
            (),
            as_of_valid,
            "neg",
        ),
    )
    lifecycle = (
        LifecycleFaultCase(
            "l1",
            "expired",
            "kb_v21_live",
            datetime(2027, 2, 15, tzinfo=UTC),
            "Expired POL-RET-001 check",
            ONLY_EXPIRED_DOCUMENTS,
            ("POL-RET-001",),
        ),
        LifecycleFaultCase(
            "l2",
            "missing",
            "kb_empty",
            as_of_valid,
            "Missing doc check",
            NO_VALID_DOCUMENT,
            (),
        ),
        LifecycleFaultCase(
            "l3",
            "conflicting",
            "kb_conflicting_policies",
            as_of_valid,
            "Conflicting POL-RET-001 policy check",
            CONFLICTING_SOURCES,
            ("POL-RET-001",),
        ),
    )
    return RetrievalBenchmarkSuite(
        name="synthetic-retrieval",
        kb_documents=(doc_ret, doc_ref),
        cases=cases,
        lifecycle_cases=lifecycle,
        lifecycle_fixtures={
            "kb_v21_live": (doc_ret, doc_ref),
            "kb_empty": (),
            "kb_conflicting_policies": (doc_ret, doc_conflict),
        },
    )


def _assert_lifecycle_all_passed(summaries: Sequence[LifecycleFaultSummary]) -> None:
    for entry in summaries:
        assert entry.passed == entry.total
