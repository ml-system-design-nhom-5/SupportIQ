"""Unit tests for benchmark safe text normalization and gated BGE prior (ADR-0043)."""

from collections.abc import Sequence

import numpy as np
from numpy.typing import NDArray

from supportiq_benchmark.adapters import CalibratedIntentAdapter, SemanticPriorOptions
from supportiq_benchmark.domain import (
    IN_SCOPE_INTENTS,
    IntentName,
    ModelPrediction,
    ScoreKind,
    blend_probability_vectors,
    normalize_english_text,
    word_ranks_from_vocab,
)

_VOCAB = {
    "[CLS]": 101,
    "the": 1996,
    "order": 2344,
    "refund": 3001,
    "cancel": 3200,
    "please": 3531,
    "track": 3650,
    "delivery": 4200,
}


class _FakeClassifier:
    def __init__(self, top_prob: float) -> None:
        self.top_prob = top_prob
        self.seen: list[str] = []

    @property
    def score_kind(self) -> ScoreKind:
        return ScoreKind.PROBABILITIES

    def classify_batch(
        self,
        messages: Sequence[str],
        labels: tuple[IntentName, ...],
    ) -> tuple[ModelPrediction, ...]:
        self.seen.extend(messages)
        rest = (1.0 - self.top_prob) / (len(labels) - 1)
        probs = (self.top_prob, *([rest] * (len(labels) - 1)))
        return tuple(
            ModelPrediction(
                predicted_intent=labels[0],
                probabilities=probs,
                score_kind=ScoreKind.PROBABILITIES,
            )
            for _ in messages
        )


class _FakeEncoder:
    def __init__(self) -> None:
        self.encoded_queries: list[str] = []

    def encode_passages(self, texts: Sequence[str]) -> NDArray[np.float32]:
        mat = np.zeros((len(texts), 2), dtype=np.float32)
        mat[:, 0] = 1.0
        mat[1, :] = np.array([0.0, 1.0], dtype=np.float32)
        return mat

    def encode_queries(self, texts: Sequence[str]) -> NDArray[np.float32]:
        self.encoded_queries.extend(texts)
        return np.tile(np.array([[0.0, 1.0]], dtype=np.float32), (len(texts), 1))


def test_text_normalization_fixes_typos_and_smart_quotes_safely() -> None:
    """Safe normalizer fixes smart quotes, repeats, and typos while keeping names/placeholders."""
    ranks = word_ranks_from_vocab(_VOCAB)
    result = normalize_english_text("Won\u2019t trakc ordr [ORDER_ID] via PayPal pleeease!", ranks)

    assert "Won't" in result
    assert "PayPal" in result
    assert "track" in result
    assert "order" in result
    assert "[ORDER_ID]" in result
    assert "please" in result


def test_blend_probability_vectors_produces_valid_simplex() -> None:
    """Blended probabilities sum to 1.0 and elevate strong semantic prior matches."""
    blended = blend_probability_vectors((0.55, 0.35, 0.10), (0.10, 0.90, 0.05))

    expected_sum = 1.0
    tolerance = 1e-9
    assert abs(sum(blended) - expected_sum) < tolerance
    assert blended[1] > blended[0]


def test_calibrated_adapter_gates_bge_queries_by_confidence() -> None:
    """Uncertain samples trigger batch BGE encoding; confident samples skip encoding."""
    labels = tuple(sorted(IN_SCOPE_INTENTS))[:3]
    ranks = word_ranks_from_vocab(_VOCAB)
    encoder = _FakeEncoder()

    confident = CalibratedIntentAdapter(
        _FakeClassifier(0.85),
        labels=labels,
        normalize_text=True,
        word_ranks=ranks,
        encoder=encoder,
    )
    confident_preds = confident.classify_batch(["trakc ordr [ORDER_ID]"], labels)
    assert confident_preds[0].predicted_intent == labels[0]
    assert encoder.encoded_queries == []

    uncertain = CalibratedIntentAdapter(
        _FakeClassifier(0.45),
        labels=labels,
        normalize_text=True,
        word_ranks=ranks,
        encoder=encoder,
        prior=SemanticPriorOptions(gate_probability=0.70, temperature=0.05, weight=0.40),
    )
    uncertain_preds = uncertain.classify_batch(["refnd please"], labels)
    assert encoder.encoded_queries == ["refund please"]
    assert uncertain_preds[0].predicted_intent == labels[1]
