"""Adapter wrapping a base classifier with safe normalization and gated BGE prior (ADR-0043)."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

import numpy as np
from numpy.typing import NDArray

from supportiq_benchmark.domain import (
    DEFAULT_PRIOR_GATE_PROBABILITY,
    DEFAULT_PRIOR_TEMPERATURE,
    DEFAULT_PRIOR_WEIGHT,
    IntentName,
    ModelPrediction,
    ScoreKind,
    blend_probability_vectors,
    normalize_english_text,
)
from supportiq_benchmark.domain.ports import IntentClassifierPort

__all__ = ("CalibratedIntentAdapter", "SemanticPriorOptions", "VectorEncoderPort")

type _FloatMatrix = NDArray[np.float32]


class VectorEncoderPort(Protocol):
    """Subset of BGE encoder methods required for zero-shot intent similarity."""

    def encode_passages(self, texts: Sequence[str]) -> _FloatMatrix: ...

    def encode_queries(self, texts: Sequence[str]) -> _FloatMatrix: ...


@dataclass(frozen=True, slots=True)
class SemanticPriorOptions:
    """Parameters governing gated semantic prior calibration."""

    gate_probability: float = DEFAULT_PRIOR_GATE_PROBABILITY
    temperature: float = DEFAULT_PRIOR_TEMPERATURE
    weight: float = DEFAULT_PRIOR_WEIGHT


class CalibratedIntentAdapter:
    """Apply optional spelling normalization and gated zero-shot BGE prior over a classifier."""

    def __init__(
        self,
        base: IntentClassifierPort,
        *,
        labels: tuple[IntentName, ...],
        normalize_text: bool = False,
        word_ranks: Mapping[str, int] | None = None,
        encoder: VectorEncoderPort | None = None,
        prior: SemanticPriorOptions | None = None,
    ) -> None:
        self._base = base
        self._labels = labels
        self._normalize_text = normalize_text
        self._word_ranks = word_ranks
        self._encoder = encoder
        self._prior = prior or SemanticPriorOptions()
        self._label_vectors: _FloatMatrix | None = None
        if encoder is not None:
            label_texts = [label.replace("_", " ") for label in labels]
            self._label_vectors = encoder.encode_passages(label_texts)

    @property
    def score_kind(self) -> ScoreKind:
        """Delegate score kind cleanly to the wrapped classifier."""
        return self._base.score_kind

    def classify_batch(
        self,
        messages: Sequence[str],
        labels: tuple[IntentName, ...],
    ) -> tuple[ModelPrediction, ...]:
        """Classify normalized messages and blend uncertain predictions with BGE similarity."""
        if not messages:
            return ()
        prepared = (
            [normalize_english_text(msg, self._word_ranks) for msg in messages]
            if self._normalize_text
            else list(messages)
        )
        predictions = list(self._base.classify_batch(prepared, labels))
        if self._encoder is None or self._label_vectors is None or labels != self._labels:
            return tuple(predictions)
        uncertain = [
            (idx, probs)
            for idx, pred in enumerate(predictions)
            if (probs := pred.probabilities) is not None
            and probs
            and max(probs) < self._prior.gate_probability
        ]
        if not uncertain:
            return tuple(predictions)
        uncertain_vecs = self._encoder.encode_queries([prepared[idx] for idx, _ in uncertain])
        sims_matrix = uncertain_vecs @ self._label_vectors.T
        for row_idx, (orig_idx, probs) in enumerate(uncertain):
            blended = blend_probability_vectors(
                probs,
                [float(score) for score in sims_matrix[row_idx].tolist()],
                temperature=self._prior.temperature,
                weight=self._prior.weight,
            )
            best_idx = max(range(len(blended)), key=lambda idx: blended[idx])
            predictions[orig_idx] = ModelPrediction(
                predicted_intent=labels[best_idx],
                probabilities=blended,
                score_kind=predictions[orig_idx].score_kind,
            )
        return tuple(predictions)
