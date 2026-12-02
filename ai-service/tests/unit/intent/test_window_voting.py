"""Window Voting: the windows of a message, and the one distribution that they vote for."""

import math

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.intent.domain import (
    IntentDistribution,
    IntentModelError,
    IntentProbability,
    distribution_from_logits,
    pool_distributions,
    split_windows,
)
from app.intent.domain.window_voting import MAX_SENTENCE_TOKENS, WINDOW_TOKENS, split_sentences

_LABELS = ("track_order", "cancel_order", "refund_policy")


def _encode(text: str) -> list[int]:
    """Give every word of a numbered text its number, so a test sees which words a window holds."""
    return [int(word) for word in text.split()]


def _distribution(*probabilities: float) -> IntentDistribution:
    entries = [
        IntentProbability(label, probability)
        for label, probability in zip(_LABELS, probabilities, strict=True)
    ]
    return IntentDistribution(tuple(sorted(entries, key=lambda entry: -entry.probability)))


def _numbers(count: int) -> str:
    return " ".join(str(number) for number in range(count))


@pytest.mark.parametrize(
    ("text", "sentences"),
    [
        ("Where is my order?", ("Where is my order?",)),
        ("It is late. Where is it now?", ("It is late.", "Where is it now?")),
        ("It is very late; where is it now", ("It is very late;", "where is it now")),
        ("It is late\nwhere is it now", ("It is late", "where is it now")),
        ("It is late \u2014 where is it now", ("It is late", "where is it now")),
        ("It is late -- where is it now", ("It is late", "where is it now")),
        # A fragment of one or two words joins the sentence before it.
        ("Where is my order? Thank you!", ("Where is my order? Thank you!",)),
        # The first fragment has no sentence before it.
        ("Hi there. Where is my order?", ("Hi there.", "Where is my order?")),
        ("An e-mail at 10.30 came", ("An e-mail at 10.30 came",)),
        ("", ("",)),
        ("  \n ", ("  \n ",)),
    ],
)
def test_sentences(text: str, sentences: tuple[str, ...]) -> None:
    assert split_sentences(text) == sentences


def test_a_short_message_is_one_window() -> None:
    assert split_windows(_numbers(MAX_SENTENCE_TOKENS), _encode) == (
        tuple(range(MAX_SENTENCE_TOKENS)),
    )


def test_a_message_without_tokens_has_no_window() -> None:
    assert split_windows(" \n ", _encode) == ()


def test_a_long_sentence_becomes_overlapping_windows() -> None:
    windows = split_windows(_numbers(MAX_SENTENCE_TOKENS + 1), _encode)

    assert windows == (tuple(range(24)), tuple(range(12, 36)), tuple(range(24, 37)))


def test_placeholders_are_normalized_before_windows_are_encoded() -> None:
    seen: list[str] = []

    def encode(text: str) -> list[int]:
        seen.append(text)
        return [1]

    split_windows("Where is [ORDER_ID_1]? Please ask [NAME_2] today.", encode)

    assert seen == ["Where is [ORDER_ID]?", "Please ask [NAME] today."]


@given(st.integers(min_value=1, max_value=400))
def test_every_token_of_a_long_sentence_is_in_a_window_that_the_model_can_read(count: int) -> None:
    windows = split_windows(_numbers(count), _encode)

    assert {token for window in windows for token in window} == set(range(count))
    longest = MAX_SENTENCE_TOKENS if len(windows) == 1 else WINDOW_TOKENS
    assert all(0 < len(window) <= longest for window in windows)


def test_one_distribution_is_returned_unchanged() -> None:
    distribution = _distribution(0.7, 0.2, 0.1)

    assert pool_distributions([distribution], _LABELS) is distribution


def test_no_distribution_is_refused() -> None:
    with pytest.raises(IntentModelError):
        pool_distributions([], _LABELS)


def test_windows_weigh_exp_of_minus_twice_their_entropy() -> None:
    sure, unsure = (0.9, 0.05, 0.05), (0.3, 0.4, 0.3)
    weights = [
        math.exp(2 * math.fsum(p * math.log(p) for p in probabilities))
        for probabilities in (sure, unsure)
    ]

    pooled = pool_distributions([_distribution(*sure), _distribution(*unsure)], _LABELS)

    for index, label in enumerate(_LABELS):
        expected = (weights[0] * sure[index] + weights[1] * unsure[index]) / sum(weights)
        assert pooled.probability_of(label) == pytest.approx(expected)


def test_a_confident_window_outvotes_several_unsure_windows() -> None:
    filler = _distribution(0.3, 0.34, 0.36)
    request = _distribution(0.98, 0.01, 0.01)

    pooled = pool_distributions([filler, filler, request, filler], _LABELS)

    assert pooled.probabilities[0].label == "track_order"


def test_the_window_peaks_hold_the_highest_probability_of_each_intent() -> None:
    windows = [_distribution(0.9, 0.05, 0.05), _distribution(0.3, 0.6, 0.1)]

    pooled = pool_distributions(windows, _LABELS)

    assert pooled.window_peaks == (
        IntentProbability("track_order", 0.9),
        IntentProbability("cancel_order", 0.6),
        IntentProbability("refund_policy", 0.1),
    )


def test_an_unsure_window_is_diluted_in_the_pool_but_keeps_its_peak() -> None:
    sure = _distribution(0.95, 0.025, 0.025)
    unsure = _distribution(0.35, 0.3, 0.35)

    pooled = pool_distributions([sure, sure, sure, unsure], _LABELS)

    assert pooled.probability_of("cancel_order") < 0.1  # noqa: PLR2004  # the threshold of FR-06
    assert pooled.highest_probability_of("cancel_order") == 0.3  # noqa: PLR2004


def test_a_distribution_that_was_not_pooled_reads_its_own_probability() -> None:
    distribution = _distribution(0.7, 0.2, 0.1)

    assert distribution.window_peaks == ()
    assert distribution.highest_probability_of("cancel_order") == 0.2  # noqa: PLR2004
    assert distribution.highest_probability_of("unknown") == 0.0


def test_a_distribution_with_a_zero_probability_is_pooled() -> None:
    pooled = pool_distributions(
        [_distribution(1.0, 0.0, 0.0), _distribution(0.0, 1.0, 0.0)], _LABELS
    )

    # A tie keeps the order of the outputs of the model.
    assert [entry.label for entry in pooled.probabilities] == list(_LABELS)
    assert [entry.probability for entry in pooled.probabilities] == [0.5, 0.5, 0.0]


@given(
    st.lists(
        st.lists(st.floats(min_value=-50, max_value=50), min_size=3, max_size=3),
        min_size=1,
        max_size=8,
    )
)
def test_the_pooled_distribution_covers_every_label_once_and_sums_to_one(
    logits: list[list[float]],
) -> None:
    pooled = pool_distributions([distribution_from_logits(row, _LABELS) for row in logits], _LABELS)

    assert sorted(entry.label for entry in pooled.probabilities) == sorted(_LABELS)
    probabilities = [entry.probability for entry in pooled.probabilities]
    assert math.fsum(probabilities) == pytest.approx(1)
    assert probabilities == sorted(probabilities, reverse=True)


@given(
    st.lists(
        st.lists(st.floats(min_value=-50, max_value=50), min_size=3, max_size=3),
        min_size=2,
        max_size=8,
    )
)
def test_a_window_peak_is_never_below_the_pooled_probability(logits: list[list[float]]) -> None:
    windows = [distribution_from_logits(row, _LABELS) for row in logits]

    pooled = pool_distributions(windows, _LABELS)

    for label in _LABELS:
        peak = max(window.probability_of(label) for window in windows)
        assert pooled.highest_probability_of(label) == peak
        assert peak >= pooled.probability_of(label) - 1e-12
