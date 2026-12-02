"""Domain ports implemented by adapters and injected by the composition root."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from supportiq_benchmark.domain.models import ModelPrediction, ModelSpec
from supportiq_benchmark.domain.retrieval import KbDocumentRecord, RawDocumentMatch
from supportiq_benchmark.domain.taxonomy import IntentName, ScoreKind

__all__ = (
    "AnalysisEndpointPort",
    "HttpAnalysisOutcome",
    "IndexedCorpusPort",
    "IntentClassifierPort",
    "LoadedModelEntry",
    "MissingModelEntry",
    "ModelInventoryEntry",
    "TextEmbeddingIndexPort",
    "TimedMatchOutcome",
)


class IntentClassifierPort(Protocol):
    """Port implemented by sklearn baseline and DistilBERT adapters."""

    @property
    def score_kind(self) -> ScoreKind: ...

    def classify_batch(
        self,
        messages: Sequence[str],
        labels: tuple[IntentName, ...],
    ) -> tuple[ModelPrediction, ...]: ...


@dataclass(frozen=True, slots=True)
class LoadedModelEntry:
    """Ready classifier adapter with optional training texts for overlap checks."""

    spec: ModelSpec
    classifier: IntentClassifierPort
    training_texts: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class MissingModelEntry:
    """Explicit placeholder when a model artifact is missing or incompatible."""

    spec: ModelSpec
    status: str
    reason: str


type ModelInventoryEntry = LoadedModelEntry | MissingModelEntry


@dataclass(frozen=True, slots=True)
class TimedMatchOutcome:
    """Content search matches plus single-query latency when measured unbatched."""

    matches: tuple[RawDocumentMatch, ...]
    elapsed_ms: float | None


class IndexedCorpusPort(Protocol):
    """Built in-memory vector index answering similarity queries over KB passages."""

    def search_batch(
        self,
        queries: Sequence[str],
        *,
        relevance_min_score: float,
        max_chunks_per_doc: int,
    ) -> tuple[tuple[RawDocumentMatch, ...], ...]: ...

    def search_timed(
        self,
        query: str,
        *,
        relevance_min_score: float,
        max_chunks_per_doc: int,
    ) -> TimedMatchOutcome: ...


class TextEmbeddingIndexPort(Protocol):
    """Encoder-backed builder producing searchable KB indexes."""

    @property
    def encoder_name(self) -> str: ...

    def build_document_index(
        self,
        documents: Sequence[KbDocumentRecord],
        *,
        max_tokens: int,
        overlap_tokens: int,
    ) -> IndexedCorpusPort: ...


@dataclass(frozen=True, slots=True)
class HttpAnalysisOutcome:
    """Subset of `POST /v1/analyses` contract payload used for live NFR-03 measurement."""

    valid_doc_ids: tuple[str, ...]
    reason_codes: tuple[str, ...]
    elapsed_ms: float


class AnalysisEndpointPort(Protocol):
    """Optional live HTTP `/v1/analyses` port."""

    def analyze(self, message: str, *, as_of_iso: str) -> HttpAnalysisOutcome: ...
