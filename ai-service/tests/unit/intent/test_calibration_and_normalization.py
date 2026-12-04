"""Unit tests for safe English normalization and gated BGE semantic prior (ADR-0043)."""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
import pytest

from app.composition_root.intent_calibration import CalibratedIntentClassifier, SemanticPriorConfig
from app.intent import (
    INTENT_LABELS,
    IntentDistribution,
    IntentModelError,
    IntentProbability,
    blend_semantic_prior,
    normalize_english_text,
    word_ranks_from_vocab,
)
from app.retrieval.adapters.in_memory_index import Vectors

_VOCAB = {
    "[PAD]": 0,
    "[UNK]": 100,
    "the": 1996,
    "order": 2344,
    "refund": 3001,
    "cancel": 3200,
    "please": 3531,
    "track": 3650,
    "shipping": 4100,
    "address": 4769,
    "payment": 5200,
    "deliver": 5600,
    "ship": 2911,
    "##ing": 2075,
    "ab": 2100,
}


def test_word_ranks_filters_specials_subwords_and_short_tokens() -> None:
    """Only alphabetic ASCII words with id >= 1996 and length >= 3 enter the rank dictionary."""
    ranks = word_ranks_from_vocab(_VOCAB)

    assert "[PAD]" not in ranks
    assert "##ing" not in ranks
    assert "ab" not in ranks
    assert ranks["order"] == _VOCAB["order"]


def test_normalize_english_text_preserves_placeholders_and_acronyms_while_fixing_typos() -> None:
    """Placeholders and acronyms stay verbatim; contractions, repeats, and typos normalize."""
    ranks = word_ranks_from_vocab(_VOCAB)
    message = (
        "Plz can\u2019t trakc my ordr [ORDER_ID_1] to VIP addddress via PayPal, shipped pleeease!"
    )

    normalized = normalize_english_text(message, ranks)

    assert "[ORDER_ID_1]" in normalized
    assert "VIP" in normalized
    assert "PayPal" in normalized
    assert "can't" in normalized
    assert "track" in normalized
    assert "order" in normalized
    assert "address" in normalized
    assert "shipped" in normalized
    assert "please" in normalized


def test_blend_semantic_prior_leaves_confident_distribution_untouched() -> None:
    """When top_prob >= 0.70, encoder similarities must never even be computed."""
    labels = ("track_order", "get_refund", "cancel_order")
    confident = IntentDistribution(
        probabilities=(
            IntentProbability("track_order", 0.75),
            IntentProbability("get_refund", 0.15),
            IntentProbability("cancel_order", 0.10),
        )
    )
    called = False

    def fail_if_called() -> Sequence[float]:
        nonlocal called
        called = True
        return (0.1, 0.9, 0.2)

    result = blend_semantic_prior(confident, labels, fail_if_called)

    assert not called
    assert result == confident


def test_blend_semantic_prior_shifts_uncertain_prediction_using_temperature_softmax() -> None:
    """When top_prob < 0.70, sharp cosine similarity shifts rank toward the prior winner."""
    labels = ("track_order", "get_refund", "cancel_order")
    uncertain = IntentDistribution(
        probabilities=(
            IntentProbability("track_order", 0.45),
            IntentProbability("get_refund", 0.40),
            IntentProbability("cancel_order", 0.15),
        )
    )

    result = blend_semantic_prior(uncertain, labels, lambda: (0.20, 0.85, 0.10))

    assert result.probabilities[0].label == "get_refund"
    total = sum(entry.probability for entry in result.probabilities)
    expected_total = 1.0
    tolerance = 1e-9
    assert abs(total - expected_total) < tolerance


def test_blend_semantic_prior_rejects_mismatched_label_count() -> None:
    """Dimension mismatch between similarities and canonical labels fails closed."""
    labels = ("track_order", "get_refund")
    uncertain = IntentDistribution(
        probabilities=(
            IntentProbability("track_order", 0.55),
            IntentProbability("get_refund", 0.45),
        )
    )

    with pytest.raises(IntentModelError):
        blend_semantic_prior(uncertain, labels, lambda: (0.5,))


@dataclass
class _StubClassifier:
    seen: list[str]
    top_prob: float

    def classify(self, message: str) -> IntentDistribution:
        self.seen.append(message)
        rest = (1.0 - self.top_prob) / (len(INTENT_LABELS) - 1)
        probs = [IntentProbability(INTENT_LABELS[0], self.top_prob)]
        probs.extend(IntentProbability(label, rest) for label in INTENT_LABELS[1:])
        return IntentDistribution(probabilities=tuple(probs))


class _StubEncoder:
    def __init__(self) -> None:
        self.queries: list[str] = []

    def token_spans(self, text: str) -> Sequence[tuple[int, int]]:
        return [(0, len(text))]

    def encode_passages(self, texts: Sequence[str]) -> Vectors:
        mat = np.zeros((len(texts), 2), dtype=np.float32)
        mat[:, 0] = 1.0
        if len(texts) > 1:
            mat[1, :] = [0.0, 1.0]
        return mat

    def encode_query(self, text: str) -> Vectors:
        self.queries.append(text)
        return np.array([0.0, 1.0], dtype=np.float32)


def test_calibrated_classifier_normalizes_and_invokes_encoder_only_when_uncertain() -> None:
    """Confident predictions skip BGE encoding; uncertain predictions blend normalized text."""
    ranks = word_ranks_from_vocab(_VOCAB)
    encoder = _StubEncoder()

    confident_stub = _StubClassifier(seen=[], top_prob=0.82)
    confident = CalibratedIntentClassifier(
        confident_stub,
        encoder,
        labels=INTENT_LABELS,
        word_ranks=ranks,
    )
    confident.classify("trakc [ORDER_ID_1]")
    assert confident_stub.seen == ["track [ORDER_ID]"]
    assert encoder.queries == []

    uncertain_stub = _StubClassifier(seen=[], top_prob=0.42)
    uncertain = CalibratedIntentClassifier(
        uncertain_stub,
        encoder,
        labels=INTENT_LABELS,
        word_ranks=ranks,
        prior=SemanticPriorConfig(gate_probability=0.70, temperature=0.05, prior_weight=0.40),
    )
    dist = uncertain.classify("I\u2019m wanting a refnd on [ORDER_ID_2]")
    assert encoder.queries == ["I'm wanting a refund on [ORDER_ID]"]
    assert dist.probabilities[0].label == INTENT_LABELS[1]
