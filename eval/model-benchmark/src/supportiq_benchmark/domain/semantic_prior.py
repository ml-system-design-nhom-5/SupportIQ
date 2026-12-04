"""Uncertainty-gated semantic prior math for classifier calibration (ADR-0043)."""

import math
from collections.abc import Sequence

__all__ = (
    "DEFAULT_PRIOR_GATE_PROBABILITY",
    "DEFAULT_PRIOR_TEMPERATURE",
    "DEFAULT_PRIOR_WEIGHT",
    "blend_probability_vectors",
    "semantic_prior_probabilities",
)

DEFAULT_PRIOR_GATE_PROBABILITY = 0.70
DEFAULT_PRIOR_TEMPERATURE = 0.05
DEFAULT_PRIOR_WEIGHT = 0.40


def semantic_prior_probabilities(
    similarities: Sequence[float],
    temperature: float = DEFAULT_PRIOR_TEMPERATURE,
) -> tuple[float, ...]:
    """Convert cosine similarities into a probability simplex with temperature scaling."""
    if (
        not similarities
        or not all(map(math.isfinite, similarities))
        or not math.isfinite(temperature)
        or temperature <= 0.0
    ):
        msg = "Semantic prior requires finite similarities and a positive temperature."
        raise ValueError(msg)
    scaled = [sim / temperature for sim in similarities]
    largest = max(scaled)
    weights = [math.exp(value - largest) for value in scaled]
    total = math.fsum(weights)
    if total <= 0.0 or not math.isfinite(total):
        msg = "Semantic prior softmax sum must be finite and positive."
        raise ValueError(msg)
    return tuple(weight / total for weight in weights)


def blend_probability_vectors(
    classifier_probs: Sequence[float],
    similarities: Sequence[float],
    *,
    temperature: float = DEFAULT_PRIOR_TEMPERATURE,
    weight: float = DEFAULT_PRIOR_WEIGHT,
) -> tuple[float, ...]:
    """Blend aligned classifier probabilities with temperature-scaled similarity prior."""
    if len(classifier_probs) != len(similarities) or not (0.0 <= weight <= 1.0):
        msg = (
            "Classifier probabilities and similarities must match in length with weight in [0, 1]."
        )
        raise ValueError(msg)
    prior = semantic_prior_probabilities(similarities, temperature=temperature)
    combined = [
        ((1.0 - weight) * clf_prob) + (weight * prior_prob)
        for clf_prob, prior_prob in zip(classifier_probs, prior, strict=True)
    ]
    total = math.fsum(combined)
    if total <= 0.0 or not math.isfinite(total):
        msg = "Blended probability vector must sum to a positive finite total."
        raise ValueError(msg)
    return tuple(score / total for score in combined)
