"""Pure statistical evaluation and NFR-11 grading for paired user-study decisions."""

import math
from collections.abc import Sequence

from supportiq_system_eval.domain.models import (
    PlaywrightReport,
    SystemEvalStatus,
    SystemEvaluationBundle,
    SystemNfrRow,
    UserStudyPair,
    UserStudySummary,
)

__all__ = (
    "NFR11_MAX_P_VALUE",
    "NFR11_MIN_STUDY_PAIRS",
    "NFR11_MIN_TIME_REDUCTION_PERCENT",
    "compute_median",
    "compute_wilcoxon_signed_rank",
    "evaluate_nfr11",
    "format_user_study_observed",
    "is_user_study_passing",
    "summarize_user_study",
)

NFR11_MIN_STUDY_PAIRS = 30
NFR11_MIN_TIME_REDUCTION_PERCENT = 20.0
NFR11_MAX_P_VALUE = 0.05

_NFR11_TARGET = "<=3 UI actions; -20% time (>=30t)"
_NFR11_SOURCES = "Playwright E2E, export_decisions study"
_ZERO_DIFFERENCE_TOLERANCE = 1e-9
_WILCOXON_MEAN_DIVISOR = 4.0
_WILCOXON_VARIANCE_DIVISOR = 24.0
_TIE_VARIANCE_DIVISOR = 48.0
_CONTINUITY_CORRECTION = 0.5
_PERCENT_SCALE = 100.0
_SQRT_TWO = math.sqrt(2.0)


def compute_median(values: Sequence[float]) -> float:
    """Compute the arithmetic median of a numeric sequence."""
    if not values:
        return 0.0
    ordered = sorted(values)
    midpoint = len(ordered) // 2
    if len(ordered) % 2 == 1:
        return ordered[midpoint]
    return (ordered[midpoint - 1] + ordered[midpoint]) / 2.0


def compute_wilcoxon_signed_rank(differences: Sequence[float]) -> tuple[float, float]:
    """Compute Wilcoxon signed-rank `W` and asymptotic two-tailed `p`-value."""
    non_zero = [diff for diff in differences if abs(diff) > _ZERO_DIFFERENCE_TOLERANCE]
    sample_count = len(non_zero)
    if sample_count == 0:
        return (0.0, 1.0)

    sorted_differences = sorted(
        ((abs(diff), diff > 0.0) for diff in non_zero),
        key=lambda entry: entry[0],
    )
    ranks, tie_sizes = _assign_average_ranks(sorted_differences)
    positive_rank_sum = math.fsum(
        ranks[index] for index in range(sample_count) if sorted_differences[index][1]
    )
    negative_rank_sum = math.fsum(
        ranks[index] for index in range(sample_count) if not sorted_differences[index][1]
    )
    statistic = min(positive_rank_sum, negative_rank_sum)

    mean_statistic = sample_count * (sample_count + 1) / _WILCOXON_MEAN_DIVISOR
    variance_numerator = sample_count * (sample_count + 1) * (2 * sample_count + 1)
    tie_adjustment = math.fsum((size**3) - size for size in tie_sizes) / _TIE_VARIANCE_DIVISOR
    variance = (variance_numerator / _WILCOXON_VARIANCE_DIVISOR) - tie_adjustment
    if variance <= 0.0:
        return (statistic, 1.0)

    deviation = abs(statistic - mean_statistic) - _CONTINUITY_CORRECTION
    z_score = max(0.0, deviation) / math.sqrt(variance)
    p_value = math.erfc(z_score / _SQRT_TWO)
    return (statistic, p_value)


def summarize_user_study(
    source_name: str,
    pairs: Sequence[UserStudyPair],
    *,
    approve_count: int,
    edit_count: int,
    reject_count: int,
) -> UserStudySummary:
    """Summarize paired handling times, reduction, Wilcoxon test, and decisions."""
    manual_times = [pair.manual_handling_ms for pair in pairs]
    assisted_times = [pair.assisted_handling_ms for pair in pairs]
    paired_differences = [pair.manual_handling_ms - pair.assisted_handling_ms for pair in pairs]

    manual_median_ms = compute_median(manual_times)
    assisted_median_ms = compute_median(assisted_times)
    time_reduction_percent = (
        ((manual_median_ms - assisted_median_ms) / manual_median_ms) * _PERCENT_SCALE
        if manual_median_ms > 0.0
        else 0.0
    )
    statistic, p_value = compute_wilcoxon_signed_rank(paired_differences)
    return UserStudySummary(
        source_name=source_name,
        pair_count=len(pairs),
        manual_median_ms=manual_median_ms,
        assisted_median_ms=assisted_median_ms,
        time_reduction_percent=time_reduction_percent,
        wilcoxon_statistic=statistic,
        wilcoxon_p_value=p_value,
        approve_count=approve_count,
        edit_count=edit_count,
        reject_count=reject_count,
    )


def is_user_study_passing(study: UserStudySummary) -> bool:
    """Return whether a study meets `>=30` pairs, `>=20%` speedup, and `p < 0.05`."""
    return (
        study.pair_count >= NFR11_MIN_STUDY_PAIRS
        and study.time_reduction_percent >= NFR11_MIN_TIME_REDUCTION_PERCENT
        and study.wilcoxon_p_value < NFR11_MAX_P_VALUE
    )


def format_user_study_observed(study: UserStudySummary) -> str:
    """Format observed handling-time study metrics and decision rates concisely."""
    parts = [
        (
            f"Study n={study.pair_count}: -{study.time_reduction_percent:.1f}% "
            f"(p={study.wilcoxon_p_value:.2e})"
        )
    ]
    if study.pair_count < NFR11_MIN_STUDY_PAIRS:
        parts.append(f"need >={NFR11_MIN_STUDY_PAIRS} pairs")
    total_decisions = study.approve_count + study.edit_count + study.reject_count
    if total_decisions > 0:
        approve_rate = (study.approve_count / total_decisions) * _PERCENT_SCALE
        edit_rate = (study.edit_count / total_decisions) * _PERCENT_SCALE
        reject_rate = (study.reject_count / total_decisions) * _PERCENT_SCALE
        parts.append(f"app={approve_rate:.1f}%/edit={edit_rate:.1f}%/rej={reject_rate:.1f}%")
    return ", ".join(parts)


def evaluate_nfr11(bundle: SystemEvaluationBundle) -> SystemNfrRow:
    """Evaluate NFR-11 UI action limits alongside optional paired user study."""
    playwright = bundle.playwright
    study = bundle.user_study
    if playwright is None and study is None:
        return _build_nfr11_row(
            "Requires >=30t study (NOT_EVALUATED); no Playwright input",
            SystemEvalStatus.NOT_EVALUATED,
        )
    if playwright is not None and not _is_playwright_passing(playwright):
        return _build_nfr11_row(
            (
                f"Playwright fail={playwright.failed_count}, "
                f"flaky={playwright.flaky_count}, skip={playwright.skipped_count}"
            ),
            SystemEvalStatus.FAIL,
        )
    return _combine_passing_ui_and_study(playwright, study)


def _assign_average_ranks(
    sorted_differences: Sequence[tuple[float, bool]],
) -> tuple[tuple[float, ...], tuple[int, ...]]:
    ranks: list[float] = []
    tie_sizes: list[int] = []
    total = len(sorted_differences)
    left_index = 0
    while left_index < total:
        reference = sorted_differences[left_index][0]
        right_index = left_index + 1
        while right_index < total:
            if abs(sorted_differences[right_index][0] - reference) >= _ZERO_DIFFERENCE_TOLERANCE:
                break
            right_index += 1
        tie_count = right_index - left_index
        average_rank = (left_index + 1 + right_index) / 2.0
        ranks.extend(average_rank for _ in range(tie_count))
        if tie_count > 1:
            tie_sizes.append(tie_count)
        left_index = right_index
    return (tuple(ranks), tuple(tie_sizes))


def _is_playwright_passing(playwright: PlaywrightReport) -> bool:
    return (
        playwright.passed_count > 0
        and playwright.failed_count == 0
        and playwright.flaky_count == 0
        and playwright.skipped_count == 0
    )


def _combine_passing_ui_and_study(
    playwright: PlaywrightReport | None,
    study: UserStudySummary | None,
) -> SystemNfrRow:
    if study is None:
        passed_count = playwright.passed_count if playwright is not None else 0
        return _build_nfr11_row(
            f"UI <=3 actions {passed_count} PASS; >=30t study NOT_EVALUATED",
            SystemEvalStatus.PARTIAL,
        )
    study_summary = format_user_study_observed(study)
    if not is_user_study_passing(study):
        prefix = f"UI {playwright.passed_count} PASS; " if playwright is not None else ""
        return _build_nfr11_row(f"{prefix}{study_summary}", SystemEvalStatus.FAIL)
    if playwright is None:
        return _build_nfr11_row(
            f"{study_summary}; Playwright NOT_EVALUATED",
            SystemEvalStatus.PARTIAL,
        )
    return _build_nfr11_row(
        f"UI <=3 actions {playwright.passed_count} PASS; {study_summary}",
        SystemEvalStatus.PASS,
    )


def _build_nfr11_row(observed: str, status: SystemEvalStatus) -> SystemNfrRow:
    return SystemNfrRow(
        "NFR-11",
        "Usability & value",
        _NFR11_TARGET,
        _NFR11_SOURCES,
        observed,
        status,
    )
