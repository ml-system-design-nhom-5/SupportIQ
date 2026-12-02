"""Window Voting: split a message into windows, and pool their intent distributions into one.

The intent model learned on short messages, so a request inside a long message is diluted or
cut off. Every window is classified on its own, and the windows vote: a confident window counts
more than an unsure one. The message itself is never edited. Pure and deterministic rules
(Window Voting design).
"""

import math
import re
from collections.abc import Callable, Sequence

from app.intent.domain.distribution import IntentDistribution, IntentModelError, IntentProbability
from app.intent.domain.preprocessing import normalize_placeholders

# The values of the validated experiment; changing one needs a new evaluation (DATA-57).
WINDOW_TOKENS = 24
WINDOW_STEP_TOKENS = 12
MAX_SENTENCE_TOKENS = 36
_MIN_SENTENCE_WORDS = 3
_ENTROPY_SHARPNESS = 2.0

_SENTENCE_BREAK = re.compile(r"(?<=[.!?;])\s+|\n+|\s+[\u2014\u2013]\s+|\s--\s")


def split_sentences(text: str) -> tuple[str, ...]:
    """Split a text into sentences; one of fewer than three words joins the sentence before it.

    Args:
        text: The text, with its placeholders already normalized. Confidential.

    Returns:
        The sentences, or the whole text when it holds none.
    """
    sentences: list[str] = []
    for part in _SENTENCE_BREAK.split(text):
        sentence = part.strip()
        if not sentence:
            continue
        if sentences and len(sentence.split()) < _MIN_SENTENCE_WORDS:
            sentences[-1] = f"{sentences[-1]} {sentence}"
        else:
            sentences.append(sentence)
    return tuple(sentences) or (text,)


def split_windows(
    message: str, encode: Callable[[str], Sequence[int]]
) -> tuple[tuple[int, ...], ...]:
    """Split a message into windows of content tokens.

    A sentence is one window. A sentence over `MAX_SENTENCE_TOKENS` becomes windows of
    `WINDOW_TOKENS` that overlap, so every token of it is in a window.

    Args:
        message: The pseudonymized message. Confidential.
        encode: Encodes a text into content tokens, without special tokens or truncation.

    Returns:
        The content tokens of each window, in message order; none for a message without tokens.
    """
    windows: list[tuple[int, ...]] = []
    for sentence in split_sentences(normalize_placeholders(message)):
        tokens = tuple(encode(sentence))
        if len(tokens) <= MAX_SENTENCE_TOKENS:
            windows.append(tokens)
            continue
        last_start = len(tokens) - WINDOW_STEP_TOKENS
        windows.extend(
            tokens[start : start + WINDOW_TOKENS]
            for start in range(0, last_start, WINDOW_STEP_TOKENS)
        )
    return tuple(window for window in windows if window)


def pool_distributions(
    distributions: Sequence[IntentDistribution], labels: Sequence[str]
) -> IntentDistribution:
    """Pool the distributions of the windows of a message into its one distribution.

    Each window weighs `exp(-2 * entropy)`, so an unsure window barely counts. The highest
    probability of each intent in any window is kept as `window_peaks`, for the authority check.

    Args:
        distributions: The distribution of each window.
        labels: The intent label of each output of the model, by index.

    Returns:
        The distribution, most likely first. A single distribution is returned unchanged.

    Raises:
        IntentModelError: There is no distribution.
    """
    if not distributions:
        raise IntentModelError
    if len(distributions) == 1:
        return distributions[0]
    weights = [math.exp(-_ENTROPY_SHARPNESS * _entropy(entry)) for entry in distributions]
    total = math.fsum(weights)
    by_window = [
        {entry.label: entry.probability for entry in distribution.probabilities}
        for distribution in distributions
    ]
    pooled = [
        IntentProbability(
            label=label,
            probability=math.fsum(
                weight * window[label] for weight, window in zip(weights, by_window, strict=True)
            )
            / total,
        )
        for label in labels
    ]
    peaks = tuple(
        IntentProbability(label=label, probability=max(window[label] for window in by_window))
        for label in labels
    )
    # `sorted` is stable, so equal probabilities keep the order of the model's outputs.
    return IntentDistribution(
        probabilities=tuple(sorted(pooled, key=lambda entry: -entry.probability)),
        window_peaks=peaks,
    )


def _entropy(distribution: IntentDistribution) -> float:
    return -math.fsum(
        entry.probability * math.log(entry.probability)
        for entry in distribution.probabilities
        if entry.probability > 0.0
    )
