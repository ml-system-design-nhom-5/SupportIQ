"""BGE dense encoder adapter, numpy in-memory vector search, and HTTP endpoint client."""

import importlib
import time
from collections.abc import Mapping, Sequence
from contextlib import AbstractContextManager, nullcontext
from pathlib import Path
from typing import Protocol, cast

import httpx
import numpy as np
from numpy.typing import NDArray
from transformers import AutoModel, AutoTokenizer

from supportiq_benchmark.domain import (
    DEFAULT_ENCODER_MAX_LENGTH,
    DEFAULT_QUERY_PREFIX,
    FetchPolicy,
    KbChunk,
    KbDocumentRecord,
    RawDocumentMatch,
    chunk_kb_document,
)
from supportiq_benchmark.domain.ports import HttpAnalysisOutcome, TimedMatchOutcome
from supportiq_benchmark.errors import BenchmarkConfigError, BundleLoadError, RetrievalEvalError

__all__ = (
    "BgeEmbeddingIndexAdapter",
    "HttpAnalysisEndpointAdapter",
    "NumpyInMemoryCorpus",
    "load_bge_embedding_index",
)

type _FloatMatrix = NDArray[np.float32]

_ENCODE_BATCH_SIZE = 32
_MATRIX_DIMS = 2
_TENSOR_FORMAT = "pt"
_OFFSETS_KEY = "offset_mapping"
_NS_PER_MS = 1_000_000.0
_HTTP_OK = 200
_ANALYSIS_TIMEOUT = httpx.Timeout(10.0, connect=5.0)


class _TensorLike(Protocol):
    def __getitem__(self, index: object) -> "_TensorLike": ...

    def detach(self) -> "_TensorLike": ...

    def cpu(self) -> "_TensorLike": ...

    def numpy(self) -> NDArray[np.float32]: ...


class _EncoderOutput(Protocol):
    last_hidden_state: _TensorLike


class _EncoderModel(Protocol):
    def __call__(self, **inputs: object) -> _EncoderOutput: ...

    def eval(self) -> object: ...

    def requires_grad_(self, requires_grad: bool) -> object: ...


class _FastTokenizer(Protocol):
    is_fast: bool

    def __call__(self, text: str | list[str], **options: object) -> Mapping[str, object]: ...


class _PretrainedFactory(Protocol):
    def from_pretrained(self, source: str | Path, *, local_files_only: bool) -> object: ...


class _TorchRuntime(Protocol):
    def set_num_threads(self, threads: int) -> None: ...

    def no_grad(self) -> AbstractContextManager[None]: ...


class NumpyInMemoryCorpus:
    """In-memory L2-normalized chunk vector index with stable cosine ranking."""

    def __init__(
        self,
        adapter: "BgeEmbeddingIndexAdapter",
        chunks: tuple[KbChunk, ...],
        vectors: _FloatMatrix,
    ) -> None:
        self._adapter = adapter
        self._chunks = chunks
        self._vectors = vectors

    def search_batch(
        self,
        queries: Sequence[str],
        *,
        relevance_min_score: float,
        max_chunks_per_doc: int,
    ) -> tuple[tuple[RawDocumentMatch, ...], ...]:
        """Encode a sequence of queries in batches and return exact per-query matches."""
        if not queries:
            return ()
        if not self._chunks:
            return tuple(() for _ in queries)
        query_vectors = self._adapter.encode_queries(queries)
        if query_vectors.ndim != _MATRIX_DIMS or query_vectors.shape[1] != self._vectors.shape[1]:
            raise RetrievalEvalError.encoder_dimension_mismatch(
                self._vectors.shape[1],
                query_vectors.shape[1] if query_vectors.ndim == _MATRIX_DIMS else 0,
            )
        scores_matrix = self._vectors @ query_vectors.T
        return tuple(
            _collect_matches(
                self._chunks,
                scores_matrix[:, col_idx],
                relevance_min_score=relevance_min_score,
                max_chunks_per_doc=max_chunks_per_doc,
            )
            for col_idx in range(len(queries))
        )

    def search_timed(
        self,
        query: str,
        *,
        relevance_min_score: float,
        max_chunks_per_doc: int,
    ) -> TimedMatchOutcome:
        """Encode and search a single unbatched query while timing wall latency."""
        started_ns = time.perf_counter_ns()
        if not self._chunks:
            elapsed_ms = (time.perf_counter_ns() - started_ns) / _NS_PER_MS
            return TimedMatchOutcome(matches=(), elapsed_ms=elapsed_ms)
        query_vec = self._adapter.encode_queries([query])[0]
        scores = self._vectors @ query_vec
        matches = _collect_matches(
            self._chunks,
            scores,
            relevance_min_score=relevance_min_score,
            max_chunks_per_doc=max_chunks_per_doc,
        )
        elapsed_ms = (time.perf_counter_ns() - started_ns) / _NS_PER_MS
        return TimedMatchOutcome(matches=matches, elapsed_ms=elapsed_ms)


class BgeEmbeddingIndexAdapter:
    """BGE-small CLS-pooled encoder implementing `TextEmbeddingIndexPort`."""

    def __init__(
        self,
        encoder_name: str,
        tokenizer: _FastTokenizer,
        model: _EncoderModel,
        *,
        query_prefix: str = DEFAULT_QUERY_PREFIX,
        max_length: int = DEFAULT_ENCODER_MAX_LENGTH,
    ) -> None:
        self._encoder_name = encoder_name
        self._tokenizer = tokenizer
        self._model = model
        self._query_prefix = query_prefix
        self._max_length = max_length

    @property
    def encoder_name(self) -> str:
        """Human-readable identifier of the loaded sentence embedding encoder."""
        return self._encoder_name

    def token_spans(self, text: str) -> Sequence[tuple[int, int]]:
        """Return character offsets for each non-special token."""
        encoded = self._tokenizer(text, add_special_tokens=False, return_offsets_mapping=True)
        offsets = cast("Sequence[Sequence[int]]", encoded[_OFFSETS_KEY])
        return tuple((int(pair[0]), int(pair[1])) for pair in offsets)

    def encode_passages(self, texts: Sequence[str]) -> _FloatMatrix:
        """Encode KB passage strings into L2-normalized float32 embeddings."""
        return self._encode_texts(list(texts))

    def encode_queries(self, texts: Sequence[str]) -> _FloatMatrix:
        """Encode customer queries with BGE passage retrieval prefix."""
        prefixed = [f"{self._query_prefix}{query.strip()}" for query in texts]
        return self._encode_texts(prefixed)

    def build_document_index(
        self,
        documents: Sequence[KbDocumentRecord],
        *,
        max_tokens: int,
        overlap_tokens: int,
    ) -> NumpyInMemoryCorpus:
        """Chunk and embed KB document versions into an in-memory vector index."""
        chunks = tuple(
            chunk
            for doc in documents
            for chunk in chunk_kb_document(
                doc,
                self.token_spans,
                max_tokens=max_tokens,
                overlap_tokens=overlap_tokens,
            )
        )
        if not chunks:
            return NumpyInMemoryCorpus(self, (), np.empty((0, 0), dtype=np.float32))
        vectors = self.encode_passages([chunk.text for chunk in chunks])
        if vectors.ndim != _MATRIX_DIMS or vectors.shape[0] != len(chunks):
            raise RetrievalEvalError.encoder_dimension_mismatch(len(chunks), vectors.shape[0])
        return NumpyInMemoryCorpus(self, chunks, vectors)

    def _encode_texts(self, texts: list[str]) -> _FloatMatrix:
        if not texts:
            return np.empty((0, 0), dtype=np.float32)
        batches: list[_FloatMatrix] = []
        with _torch_no_grad_context():
            for offset in range(0, len(texts), _ENCODE_BATCH_SIZE):
                chunk_texts = texts[offset : offset + _ENCODE_BATCH_SIZE]
                inputs = self._tokenizer(
                    chunk_texts,
                    max_length=self._max_length,
                    padding=True,
                    truncation=True,
                    return_tensors=_TENSOR_FORMAT,
                )
                try:
                    hidden = self._model(**inputs).last_hidden_state
                    raw_vectors = hidden[:, 0].detach().cpu().numpy()
                except RuntimeError as error:
                    raise RetrievalEvalError.encoder_failed(str(error)) from error
                batches.append(_l2_normalize(raw_vectors))
        return np.vstack(batches).astype(np.float32)


class HttpAnalysisEndpointAdapter:
    """Optional live HTTP `/v1/analyses` client for contract-based Mode B verification."""

    def __init__(self, base_url: str, service_token: str) -> None:
        normalized = base_url.rstrip("/")
        if not normalized.startswith(("http://", "https://")):
            raise BenchmarkConfigError.invalid_http_target(base_url)
        if not service_token.strip():
            raise BenchmarkConfigError.missing_service_token()
        self._endpoint_url = f"{normalized}/v1/analyses"
        self._headers = {
            "Authorization": f"Bearer {service_token}",
            "Content-Type": "application/json",
            "User-Agent": "supportiq-retrieval-eval",
        }

    def analyze(self, message: str, *, as_of_iso: str) -> HttpAnalysisOutcome:
        """Execute a deterministic non-LLM analysis request over `/v1/analyses`."""
        payload = {"message": message, "as_of": as_of_iso}
        started_ns = time.perf_counter_ns()
        try:
            with httpx.Client(
                trust_env=False,
                follow_redirects=False,
                timeout=_ANALYSIS_TIMEOUT,
            ) as client:
                response = client.post(self._endpoint_url, headers=self._headers, json=payload)
        except httpx.HTTPError as error:
            raise RetrievalEvalError.http_analysis_failed(self._endpoint_url, str(error)) from error
        elapsed_ms = (time.perf_counter_ns() - started_ns) / _NS_PER_MS
        if response.status_code != _HTTP_OK:
            raise RetrievalEvalError.http_analysis_failed(
                self._endpoint_url, f"HTTP {response.status_code}"
            )
        return _parse_analysis_response(response.json(), self._endpoint_url, elapsed_ms)


def load_bge_embedding_index(
    model_id: str,
    source: str | Path,
    *,
    cpu_threads: int,
    fetch_policy: FetchPolicy,
    query_prefix: str = DEFAULT_QUERY_PREFIX,
    max_length: int = DEFAULT_ENCODER_MAX_LENGTH,
) -> BgeEmbeddingIndexAdapter:
    """Load `BAAI/bge-small-en-v1.5` locally or from verified HF snapshot directory."""
    _configure_torch_threads(cpu_threads)
    if isinstance(source, Path) and not source.is_dir():
        raise BundleLoadError.missing_model_folder(model_id, source)
    cache_only = fetch_policy is FetchPolicy.CACHE_ONLY
    try:
        tokenizer = cast(
            "_FastTokenizer",
            cast("_PretrainedFactory", AutoTokenizer).from_pretrained(
                source,
                local_files_only=cache_only,
            ),
        )
        model = cast(
            "_EncoderModel",
            cast("_PretrainedFactory", AutoModel).from_pretrained(
                source,
                local_files_only=cache_only,
            ),
        )
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, ImportError) as error:
        raise BundleLoadError.transformers_load_failed(model_id, str(error)) from error

    if not tokenizer.is_fast:
        raise BundleLoadError.transformers_load_failed(model_id, "tokenizer lacks offset_mapping")
    model.eval()
    model.requires_grad_(False)
    return BgeEmbeddingIndexAdapter(
        model_id,
        tokenizer,
        model,
        query_prefix=query_prefix,
        max_length=max_length,
    )


def _l2_normalize(vectors: NDArray[np.float32]) -> _FloatMatrix:
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    if not np.all(np.isfinite(vectors)) or not np.all(norms > 0):
        raise RetrievalEvalError.encoder_zero_norm()
    return (vectors / norms).astype(np.float32)


def _collect_matches(
    chunks: tuple[KbChunk, ...],
    scores: NDArray[np.float32],
    *,
    relevance_min_score: float,
    max_chunks_per_doc: int,
) -> tuple[RawDocumentMatch, ...]:
    snippets_by_key: dict[tuple[str, str], list[str]] = {}
    best_by_key: dict[tuple[str, str], tuple[KbDocumentRecord, float]] = {}
    order: list[int] = np.argsort(-scores, kind="stable").tolist()
    for pos in order:
        score = float(scores[pos])
        if score < relevance_min_score:
            break
        chunk = chunks[pos]
        key = (chunk.document.document_id, chunk.document.version)
        kept = snippets_by_key.setdefault(key, [])
        best_by_key.setdefault(key, (chunk.document, score))
        if len(kept) < max_chunks_per_doc:
            kept.append(chunk.snippet)
    return tuple(
        RawDocumentMatch(document=doc, score=score, snippets=tuple(snippets_by_key[key]))
        for key, (doc, score) in best_by_key.items()
    )


def _parse_analysis_response(
    raw_body: object,
    endpoint_url: str,
    elapsed_ms: float,
) -> HttpAnalysisOutcome:
    if not isinstance(raw_body, dict):
        raise RetrievalEvalError.http_analysis_failed(endpoint_url, "non-object JSON response")
    body = cast("dict[str, object]", raw_body)
    valid_ids: list[str] = []
    raw_docs = body.get("documents", ())
    if isinstance(raw_docs, list):
        for entry in cast("list[object]", raw_docs):
            if not isinstance(entry, dict):
                continue
            doc_obj = cast("dict[str, object]", entry)
            if doc_obj.get("validity") == "valid":
                doc_id = str(doc_obj.get("document_id", ""))
                if doc_id and doc_id not in valid_ids:
                    valid_ids.append(doc_id)
    routing_obj = body.get("routing")
    reason_codes: tuple[str, ...] = ()
    if isinstance(routing_obj, dict):
        raw_codes = cast("dict[str, object]", routing_obj).get("reason_codes", ())
        if isinstance(raw_codes, list):
            reason_codes = tuple(str(code) for code in cast("list[object]", raw_codes))
    return HttpAnalysisOutcome(
        valid_doc_ids=tuple(valid_ids),
        reason_codes=reason_codes,
        elapsed_ms=elapsed_ms,
    )


def _configure_torch_threads(cpu_threads: int) -> None:
    try:
        torch_mod = cast("_TorchRuntime", importlib.import_module("torch"))
    except ModuleNotFoundError as error:
        raise BundleLoadError.torch_missing() from error
    torch_mod.set_num_threads(cpu_threads)


def _torch_no_grad_context() -> AbstractContextManager[None]:
    try:
        torch_mod = cast("_TorchRuntime", importlib.import_module("torch"))
    except ModuleNotFoundError:
        return nullcontext()
    return torch_mod.no_grad()
