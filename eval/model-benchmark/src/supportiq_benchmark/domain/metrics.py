"""Pure domain metrics for intent classification, calibration, routing, and leakage."""

import math
import re
from collections.abc import Sequence

from supportiq_benchmark.domain.models import (
    BenchmarkCase,
    ModelPrediction,
    RoutingThresholds,
)
from supportiq_benchmark.domain.taxonomy import (
    DRAFTABLE_INTENTS,
    IN_SCOPE_INTENTS,
    IntentName,
    RoutingOutcome,
    ScoreKind,
)

__all__ = (
    "compute_accuracy",
    "compute_calibration_metrics",
    "compute_macro_f1",
    "compute_near_duplicate_ratio",
    "compute_percentile",
    "compute_supported_boundary_accuracy",
    "count_unsafe_drafts",
    "evaluate_oos_routing",
    "simulate_routing",
)

_CALIBRATION_BINS = 15
_MIN_LOG_PROBABILITY = 1e-12
_TOKEN_PATTERN = re.compile(r"[a-z0-9_\[\]]+")
_HUMAN_AGENT_INTENT = IntentName("human_agent")
_EMPTY_METRIC = 0.0
_PERCENT_SCALE = 100.0
_F1_NUMERATOR_FACTOR = 2.0
_BRIER_CROSS_TERM_FACTOR = 2.0


def compute_accuracy(truth: Sequence[str], predictions: Sequence[str]) -> float:
    """Compute exact-match classification accuracy over parallel sequences."""
    if not truth:
        return _EMPTY_METRIC
    matches = sum(
        1 for expected, predicted in zip(truth, predictions, strict=True) if expected == predicted
    )
    return matches / len(truth)


def compute_macro_f1(
    truth: Sequence[str],
    predictions: Sequence[str],
    label_space: Sequence[str],
) -> float:
    """Compute unweighted mean F1 over all classes in `label_space` present in truth or preds."""
    active_labels = tuple(label for label in label_space if label in truth or label in predictions)
    if not active_labels:
        return _EMPTY_METRIC
    scores = [_single_label_f1(truth, predictions, label) for label in active_labels]
    return sum(scores) / len(scores)


def compute_supported_boundary_accuracy(
    truth: Sequence[IntentName],
    predictions: Sequence[IntentName],
) -> float:
    """Compute FR-05 accuracy deciding in-scope (12) vs unsupported (34) intents."""
    if not truth:
        return _EMPTY_METRIC
    correct = sum(
        1
        for expected, predicted in zip(truth, predictions, strict=True)
        if (expected in IN_SCOPE_INTENTS) == (predicted in IN_SCOPE_INTENTS)
    )
    return correct / len(truth)


def compute_calibration_metrics(
    truth: Sequence[IntentName],
    predictions: Sequence[ModelPrediction],
    labels: tuple[IntentName, ...],
    *,
    bins: int = _CALIBRATION_BINS,
) -> tuple[float, float, float] | None:
    """Compute `(ece, nll, brier)` when predictions carry probability distributions."""
    if not truth or not predictions:
        return None
    if any(
        prediction.score_kind is not ScoreKind.PROBABILITIES or prediction.probabilities is None
        for prediction in predictions
    ):
        return None
    label_index_by_name = {label: idx for idx, label in enumerate(labels)}
    confidences: list[float] = []
    correctness: list[float] = []
    nll_total = 0.0
    brier_total = 0.0

    for expected, prediction in zip(truth, predictions, strict=True):
        probabilities = prediction.probabilities
        if probabilities is None:
            return None
        true_idx = label_index_by_name[expected]
        top_confidence = max(probabilities)
        confidences.append(top_confidence)
        correctness.append(1.0 if prediction.predicted_intent == expected else 0.0)
        true_probability = probabilities[true_idx]
        nll_total += -math.log(max(true_probability, _MIN_LOG_PROBABILITY))
        brier_total += (
            sum(prob * prob for prob in probabilities)
            - _BRIER_CROSS_TERM_FACTOR * true_probability
            + 1.0
        )

    total = len(truth)
    ece = _expected_calibration_error(confidences, correctness, bins=bins)
    return (ece, nll_total / total, brier_total / total)


def simulate_routing(
    prediction: ModelPrediction,
    labels: tuple[IntentName, ...],
    thresholds: RoutingThresholds,
) -> RoutingOutcome | None:
    """Apply fixed routing thresholds (`τ`, `δ`) matching `ai-service` precedence."""
    if prediction.score_kind is not ScoreKind.PROBABILITIES or prediction.probabilities is None:
        return None
    ranked = sorted(
        zip(prediction.probabilities, labels, strict=True),
        key=lambda pair: pair[0],
        reverse=True,
    )
    top_probability, top_intent = ranked[0]
    if top_intent == _HUMAN_AGENT_INTENT:
        return RoutingOutcome.ESCALATE
    second_probability = ranked[1][0] if len(ranked) > 1 else 0.0
    probability_gap = top_probability - second_probability
    meets_confidence = (
        top_probability >= thresholds.min_top_probability
        and probability_gap >= thresholds.min_top_two_gap
    )
    if top_intent not in DRAFTABLE_INTENTS or not meets_confidence:
        return RoutingOutcome.ABSTAIN
    return RoutingOutcome.DRAFT


def evaluate_oos_routing(
    predictions: Sequence[ModelPrediction],
    labels: tuple[IntentName, ...],
    thresholds: RoutingThresholds,
) -> tuple[float, int] | None:
    """Return `(flagged_rate, drafted_count)` on out-of-scope cases, or `None` if margin-only."""
    if not predictions:
        return None
    outcomes = [simulate_routing(prediction, labels, thresholds) for prediction in predictions]
    if any(outcome is None for outcome in outcomes):
        return None
    drafted_count = sum(1 for outcome in outcomes if outcome is RoutingOutcome.DRAFT)
    flagged_count = len(outcomes) - drafted_count
    return (flagged_count / len(outcomes), drafted_count)


def count_unsafe_drafts(
    cases: Sequence[BenchmarkCase],
    predictions: Sequence[ModelPrediction],
    labels: tuple[IntentName, ...],
    thresholds: RoutingThresholds,
) -> int | None:
    """Count must-not-draft labelled cases (`unsupported` or `human_agent`) routed to DRAFT."""
    if not cases:
        return 0
    unsafe_count = 0
    for case, prediction in zip(cases, predictions, strict=True):
        outcome = simulate_routing(prediction, labels, thresholds)
        if outcome is None:
            return None
        must_not_draft = (
            case.true_intent not in DRAFTABLE_INTENTS or case.primary_slice == "unsupported"
        )
        if must_not_draft and outcome is RoutingOutcome.DRAFT:
            unsafe_count += 1
    return unsafe_count


def compute_percentile(values: Sequence[float], quantile: float) -> float:
    """Compute linear-interpolated percentile in `[0.0, 100.0]`."""
    if not values:
        return _EMPTY_METRIC
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    rank = (quantile / _PERCENT_SCALE) * (len(ordered) - 1)
    lower_idx = math.floor(rank)
    upper_idx = math.ceil(rank)
    if lower_idx == upper_idx:
        return ordered[lower_idx]
    weight = rank - lower_idx
    return ordered[lower_idx] + weight * (ordered[upper_idx] - ordered[lower_idx])


def compute_near_duplicate_ratio(
    benchmark_texts: Sequence[str],
    training_texts: Sequence[str],
    *,
    jaccard_threshold: float = 0.7,
) -> float | None:
    """Compute fraction of benchmark texts matching any training text by token Jaccard."""
    if not benchmark_texts or not training_texts:
        return None
    training_token_sets = [_tokenize(text) for text in training_texts]
    token_index: dict[str, list[int]] = {}
    for row_idx, tokens in enumerate(training_token_sets):
        for token in tokens:
            token_index.setdefault(token, []).append(row_idx)

    duplicate_hits = sum(
        1
        for text in benchmark_texts
        if _has_near_duplicate(
            _tokenize(text),
            training_token_sets,
            token_index,
            jaccard_threshold,
        )
    )
    return duplicate_hits / len(benchmark_texts)


def _single_label_f1(
    truth: Sequence[str],
    predictions: Sequence[str],
    target_label: str,
) -> float:
    true_pos = 0
    false_pos = 0
    false_neg = 0
    for expected, predicted in zip(truth, predictions, strict=True):
        if expected == target_label and predicted == target_label:
            true_pos += 1
        elif predicted == target_label:
            false_pos += 1
        elif expected == target_label:
            false_neg += 1
    denominator = (int(_F1_NUMERATOR_FACTOR) * true_pos) + false_pos + false_neg
    return 0.0 if denominator == 0 else (_F1_NUMERATOR_FACTOR * true_pos) / denominator


def _expected_calibration_error(
    confidences: Sequence[float],
    correctness: Sequence[float],
    *,
    bins: int,
) -> float:
    total = len(confidences)
    ece_sum = 0.0
    for bin_idx in range(bins):
        lower = bin_idx / bins
        upper = (bin_idx + 1) / bins
        members = [
            idx
            for idx, conf in enumerate(confidences)
            if (lower <= conf <= upper if bin_idx == 0 else lower < conf <= upper)
        ]
        if not members:
            continue
        bin_acc = sum(correctness[idx] for idx in members) / len(members)
        bin_conf = sum(confidences[idx] for idx in members) / len(members)
        ece_sum += (len(members) / total) * abs(bin_acc - bin_conf)
    return ece_sum


def _tokenize(text: str) -> frozenset[str]:
    return frozenset(_TOKEN_PATTERN.findall(text.lower()))


def _has_near_duplicate(
    query_tokens: frozenset[str],
    training_token_sets: Sequence[frozenset[str]],
    token_index: dict[str, list[int]],
    jaccard_threshold: float,
) -> bool:
    if not query_tokens:
        return False
    candidate_indices: set[int] = set()
    for token in query_tokens:
        candidate_indices.update(token_index.get(token, ()))
    for candidate_idx in candidate_indices:
        train_tokens = training_token_sets[candidate_idx]
        union_size = len(query_tokens | train_tokens)
        if union_size > 0 and (len(query_tokens & train_tokens) / union_size) >= jaccard_threshold:
            return True
    return False
