#!/usr/bin/env python3
"""Evaluate user value study decision records for handling time reduction (NFR-11)."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Evaluate user value study results.")
    parser.add_argument(
        "--decisions",
        type=Path,
        default=ROOT / "exports/decisions_study.jsonl",
        help="Path to decisions JSONL export",
    )
    parser.add_argument(
        "--output-report",
        type=Path,
        default=ROOT / "artifacts/evaluation/user_study_report.md",
        help="Path to output Markdown report",
    )
    return parser.parse_args()


def compute_wilcoxon_signed_rank(diffs: list[float]) -> tuple[float, float]:
    """Compute Wilcoxon signed-rank test statistic and asymptotic p-value."""
    # Filter zero differences
    non_zero = [d for d in diffs if abs(d) > 1e-9]
    n = len(non_zero)
    if n == 0:
        return 0.0, 1.0

    # Rank absolute differences
    abs_diffs = [(abs(d), d > 0) for d in non_zero]
    abs_diffs.sort(key=lambda x: x[0])

    ranks = []
    i = 0
    while i < n:
        j = i
        while j < n and abs(abs_diffs[j][0] - abs_diffs[i][0]) < 1e-9:
            j += 1
        avg_rank = (i + 1 + j) / 2.0
        for _ in range(i, j):
            ranks.append(avg_rank)
        i = j

    w_pos = sum(ranks[k] for k in range(n) if abs_diffs[k][1])
    w_neg = sum(ranks[k] for k in range(n) if not abs_diffs[k][1])
    w_stat = min(w_pos, w_neg)

    # Normal approximation for n >= 15
    mean_w = n * (n + 1) / 4.0
    var_w = n * (n + 1) * (2 * n + 1) / 24.0
    std_w = math.sqrt(var_w)

    z = (abs(w_stat - mean_w) - 0.5) / std_w
    # Two-tailed p-value from normal CDF
    p_value = 2.0 * (1.0 - 0.5 * (1.0 + math.erf(z / math.sqrt(2.0))))
    return w_stat, p_value


def main() -> int:
    args = parse_args()
    if not args.decisions.exists():
        print(f"Error: {args.decisions} not found", file=sys.stderr)
        return 1

    records_by_pair: dict[str, dict[str, dict]] = {}
    with open(args.decisions, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rec = json.loads(line)
                pair_id = rec.get("study_pair_id")
                mode = rec.get("handling_mode")
                if pair_id and mode:
                    if pair_id not in records_by_pair:
                        records_by_pair[pair_id] = {}
                    records_by_pair[pair_id][mode] = rec

    print(f"Loaded decisions for {len(records_by_pair)} study pairs.")

    manual_times = []
    assisted_times = []
    paired_diffs = []

    for pair_id, pair in sorted(records_by_pair.items()):
        if "manual" in pair and "assisted" in pair:
            m_sec = pair["manual"]["handling_time_ms"] / 1000.0
            a_sec = pair["assisted"]["handling_time_ms"] / 1000.0
            manual_times.append(m_sec)
            assisted_times.append(a_sec)
            # diff = manual - assisted (positive means assisted is faster)
            paired_diffs.append(m_sec - a_sec)

    if not paired_diffs:
        print("Error: No complete pairs found.", file=sys.stderr)
        return 1

    manual_times.sort()
    assisted_times.sort()
    n = len(manual_times)

    m_median = manual_times[n // 2] if n % 2 != 0 else (manual_times[n // 2 - 1] + manual_times[n // 2]) / 2.0
    a_median = assisted_times[n // 2] if n % 2 != 0 else (assisted_times[n // 2 - 1] + assisted_times[n // 2]) / 2.0

    reduction_pct = ((m_median - a_median) / m_median) * 100.0
    w_stat, p_val = compute_wilcoxon_signed_rank(paired_diffs)

    print(f"\nUser Value Study Results (NFR-11):")
    print(f"Total Evaluated Pairs: {n}")
    print(f"Manual Median Handling Time: {m_median:.1f} s")
    print(f"Assisted Median Handling Time: {a_median:.1f} s")
    print(f"Median Time Reduction: {reduction_pct:.2f}% (Target: >= 20.0%)")
    print(f"Wilcoxon Signed-Rank W: {w_stat:.1f}, p-value: {p_val:.6e} (Target: p < 0.05)")

    is_passed = reduction_pct >= 20.0 and p_val < 0.05
    incomplete = len(records_by_pair) - n
    # The normal approximation of the Wilcoxon test is reliable from about 15 pairs on.
    approximation_note = (
        "normal approximation, reliable for this sample size"
        if n >= 15
        else f"normal approximation with only {n} pairs: not reliable below 15 pairs"
    )

    # Generate Markdown Report. Every value below is computed from the decision export; nothing
    # about the study design is stated unless the export records it (DATA-48).
    args.output_report.parent.mkdir(parents=True, exist_ok=True)
    report_content = f"""# User Value Study Evaluation Report (NFR-11)

- **Date:** {datetime.now(timezone.utc).isoformat()}
- **Evaluation Source:** `{args.decisions.name}`
- **Sample Size:** {n} complete pairs of handling times (manual and assisted); {incomplete} incomplete pairs left out

## Summary Metrics

| Metric | Target | Measured | Status |
|---|---|---|---|
| **Median Handling Time Reduction** | $\\ge 20.0\\%$ | **{reduction_pct:.2f}%** | {'PASS' if reduction_pct >= 20.0 else 'FAIL'} |
| **Manual Median Handling Time** | — | **{m_median:.1f} s** | INFO |
| **Assisted Median Handling Time** | — | **{a_median:.1f} s** | INFO |
| **Wilcoxon Signed-Rank Significance** | $p < 0.05$ | **$p = {p_val:.2e}$** ($W = {w_stat:.1f}$) | {'PASS' if p_val < 0.05 else 'FAIL'} |

## Method

- Test: two-sided Wilcoxon signed-rank test on the paired differences (manual minus assisted), {approximation_note}.
- Pairs: grouped by `study_pair_id`; a pair counts only when it has both a `manual` and an `assisted` record.
- Not recorded in the decision export, so not reported here: the scenario set, the order of the conditions (counterbalancing), and any measure of reply quality.
"""
    with open(args.output_report, "w", encoding="utf-8") as f:
        f.write(report_content)
    print(f"Report written to {args.output_report}")

    return 0 if is_passed else 1


if __name__ == "__main__":
    sys.exit(main())
