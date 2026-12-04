"""Uncertainty-gated semantic prior fusion for intent distributions (ADR-0043).

Keeps confident classifier predictions untouched (`top_prob >= gate_probability`) and blends low-
confidence predictions with temperature-scaled zero-shot similarity scores over canonical intent
descriptions. Pure standard library (ARCH-12).
"""

import math
from collections.abc import Callable, Sequence

from app.intent.domain.distribution import (
    IntentDistribution,
    IntentModelError,
    IntentProbability,
)

DEFAULT_PRIOR_GATE_PROBABILITY = 0.70
DEFAULT_PRIOR_TEMPERATURE = 0.05
DEFAULT_PRIOR_WEIGHT = 0.40


def semantic_prior_probabilities(
    similarities: Sequence[float],
    temperature: float = DEFAULT_PRIOR_TEMPERATURE,
) -> tuple[float, ...]:
    """Turn cosine similarities into a probability simplex with temperature scaling.

    Args:
        similarities: Query-to-label cosine similarities aligned to `labels`.
        temperature: Positive temperature `tau` sharpening the cosine softmax.

    Returns:
        Probabilities summing to 1.0 in the order of `similarities`.

    Raises:
        IntentModelError: Similarities are empty, non-finite, or `temperature <= 0`.
    """
    if (
        not similarities
        or not all(map(math.isfinite, similarities))
        or not math.isfinite(temperature)
        or temperature <= 0.0
    ):
        raise IntentModelError
    scaled = [sim / temperature for sim in similarities]
    largest = max(scaled)
    weights = [math.exp(value - largest) for value in scaled]
    total = math.fsum(weights)
    if total <= 0.0 or not math.isfinite(total):
        raise IntentModelError
    return tuple(weight / total for weight in weights)


def blend_semantic_prior(
    distribution: IntentDistribution,
    labels: Sequence[str],
    similarities_for_query: Callable[[], Sequence[float]],
    *,
    gate_probability: float = DEFAULT_PRIOR_GATE_PROBABILITY,
    temperature: float = DEFAULT_PRIOR_TEMPERATURE,
    weight: float = DEFAULT_PRIOR_WEIGHT,
) -> IntentDistribution:
    """Blend `distribution` with a semantic prior only when `top_prob < gate_probability`.

    Args:
        distribution: Base classifier probability distribution.
        labels: Canonical intent labels aligned with `similarities_for_query`.
        similarities_for_query: Lazy callback returning query-to-label cosine similarities.
        gate_probability: Threshold below which the semantic prior is invoked.
        temperature: Cosine similarity softmax temperature.
        weight: Mixing weight `w` in `[0, 1]` assigned to the semantic prior.

    Returns:
        Sorted `IntentDistribution`, unchanged when already confident.

    Raises:
        IntentModelError: Label set mismatch, invalid weight/gate, or invalid similarity vector.
    """
    if (
        not labels
        or not (0.0 <= gate_probability <= 1.0)
        or not (0.0 <= weight <= 1.0)
        or not distribution.probabilities
    ):
        raise IntentModelError
    top_prob = max(entry.probability for entry in distribution.probabilities)
    if top_prob >= gate_probability or weight == 0.0:
        return distribution
    similarities = similarities_for_query()
    if len(similarities) != len(labels):
        raise IntentModelError
    prior = semantic_prior_probabilities(similarities, temperature)
    prob_by_label = {entry.label: entry.probability for entry in distribution.probabilities}
    if set(prob_by_label) != set(labels):
        raise IntentModelError
    combined = [
        ((1.0 - weight) * prob_by_label[label]) + (weight * prior_prob)
        for label, prior_prob in zip(labels, prior, strict=True)
    ]
    total = math.fsum(combined)
    if total <= 0.0 or not math.isfinite(total):
        raise IntentModelError
    normalized = [
        IntentProbability(label=label, probability=score / total)
        for label, score in zip(labels, combined, strict=True)
    ]
    return IntentDistribution(
        probabilities=tuple(sorted(normalized, key=lambda entry: -entry.probability)),
        window_peaks=distribution.window_peaks,
    )
