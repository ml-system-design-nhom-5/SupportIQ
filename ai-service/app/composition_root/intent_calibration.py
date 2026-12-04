"""Composition-root calibration wrapper combining DistilBERT with BGE semantic prior (ADR-0043)."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from app.intent import (
    DEFAULT_PRIOR_GATE_PROBABILITY,
    DEFAULT_PRIOR_TEMPERATURE,
    DEFAULT_PRIOR_WEIGHT,
    IntentClassifier,
    IntentDistribution,
    blend_semantic_prior,
    normalize_english_text,
    normalize_placeholders,
)
from app.retrieval.adapters.in_memory_index import TextEncoder, Vectors


@dataclass(frozen=True, slots=True)
class SemanticPriorConfig:
    """Hyperparameters controlling uncertainty-gated semantic prior blending."""

    gate_probability: float = DEFAULT_PRIOR_GATE_PROBABILITY
    temperature: float = DEFAULT_PRIOR_TEMPERATURE
    prior_weight: float = DEFAULT_PRIOR_WEIGHT


class CalibratedIntentClassifier:
    """Apply safe text normalization and uncertainty-gated BGE semantic prior fusion."""

    def __init__(
        self,
        base: IntentClassifier,
        encoder: TextEncoder,
        *,
        labels: Sequence[str],
        word_ranks: Mapping[str, int] | None = None,
        prior: SemanticPriorConfig | None = None,
    ) -> None:
        """Pre-encode canonical intent labels and store normalization configuration.

        Args:
            base: Base classifier producing the full 46-class distribution.
            encoder: L2-normalized sentence encoder used for retrieval and uncertain intent prior.
            labels: Canonical intent names in model order.
            word_ranks: Optional WordPiece corpus-rank lookup for spelling normalization.
            prior: Optional uncertainty-gate and softmax fusion parameters.
        """
        self._base = base
        self._encoder = encoder
        self._labels = tuple(labels)
        self._word_ranks = word_ranks
        self._prior = prior or SemanticPriorConfig()
        label_texts = tuple(label.replace("_", " ") for label in self._labels)
        self._label_vectors: Vectors = encoder.encode_passages(label_texts)

    def classify(self, message: str) -> IntentDistribution:
        """Normalize text safely, run the base classifier, and blend BGE prior when uncertain.

        Args:
            message: Pseudonymized customer message.

        Returns:
            Sorted intent probability distribution across all canonical labels.
        """
        normalized = normalize_english_text(normalize_placeholders(message), self._word_ranks)
        distribution = self._base.classify(normalized)
        return blend_semantic_prior(
            distribution,
            self._labels,
            lambda: self._similarities_for(normalized),
            gate_probability=self._prior.gate_probability,
            temperature=self._prior.temperature,
            weight=self._prior.prior_weight,
        )

    def _similarities_for(self, query: str) -> Sequence[float]:
        query_vector = self._encoder.encode_query(query)
        scores = (self._label_vectors @ query_vector).tolist()
        return tuple(float(score) for score in scores)
