"""Domain ports implemented by adapters and injected by the composition root."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from supportiq_benchmark.domain.models import ModelPrediction, ModelSpec
from supportiq_benchmark.domain.taxonomy import IntentName, ScoreKind

__all__ = (
    "IntentClassifierPort",
    "LoadedModelEntry",
    "MissingModelEntry",
    "ModelInventoryEntry",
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
