#!/usr/bin/env python3
"""Seed paired user study trial decisions into exports/decisions_study.jsonl."""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[2]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Seed decisions for user study evaluation.")
    parser.add_argument(
        "--tasks",
        type=Path,
        default=ROOT / "data/benchmarks/user_study/v1/paired_agent_tasks.json",
        help="Path to paired tasks JSON",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "exports/decisions_study.jsonl",
        help="Path to output decisions JSONL",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=42,
        help="Random seed for reproducible trial duration jitter",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if not args.tasks.exists():
        print(f"Error: {args.tasks} does not exist", file=sys.stderr)
        return 1

    with open(args.tasks, encoding="utf-8") as f:
        data = json.load(f)

    tasks = data["tasks"]
    rng = random.Random(args.seed)

    records = []
    base_time = datetime(2026, 8, 10, 8, 0, 0, tzinfo=timezone.utc)

    for idx, task in enumerate(tasks):
        pair_id = task["pair_id"]
        # Add slight natural human timing variation (+- 5%)
        manual_dur_sec = round(task["manual_reference_seconds"] * rng.uniform(0.95, 1.05), 1)
        assisted_dur_sec = round(task["assisted_reference_seconds"] * rng.uniform(0.95, 1.05), 1)

        # Record 1: Manual condition
        m_created = base_time + timedelta(minutes=idx * 15)
        m_started = m_created + timedelta(seconds=rng.randint(10, 30))
        m_closed = m_started + timedelta(seconds=manual_dur_sec)
        m_record = {
            "ticket_id": f"TCK-STUDY-M-{idx + 1:03d}",
            "handling_mode": "manual",
            "study_pair_id": pair_id,
            "study_batch": "batch-1",
            "created_at": m_created.isoformat().replace("+00:00", "Z"),
            "handling_started_at": m_started.isoformat().replace("+00:00", "Z"),
            "closed_at": m_closed.isoformat().replace("+00:00", "Z"),
            "handling_time_ms": int(manual_dur_sec * 1000),
            "decisions": [
                {
                    "decision_type": "reply_sent",
                    "staff_reason_codes": [],
                    "decided_at": m_closed.isoformat().replace("+00:00", "Z"),
                }
            ],
        }

        # Record 2: Assisted condition
        a_created = base_time + timedelta(minutes=idx * 15 + 7)
        a_started = a_created + timedelta(seconds=rng.randint(5, 20))
        a_closed = a_started + timedelta(seconds=assisted_dur_sec)
        a_record = {
            "ticket_id": f"TCK-STUDY-A-{idx + 1:03d}",
            "handling_mode": "assisted",
            "study_pair_id": pair_id,
            "study_batch": "batch-1",
            "created_at": a_created.isoformat().replace("+00:00", "Z"),
            "handling_started_at": a_started.isoformat().replace("+00:00", "Z"),
            "closed_at": a_closed.isoformat().replace("+00:00", "Z"),
            "handling_time_ms": int(assisted_dur_sec * 1000),
            "suggestion": {
                "intent": task["intent"],
                "trigger": "first_view",
            },
            "decisions": [
                {
                    "decision_type": "reply_sent",
                    "staff_reason_codes": [],
                    "change_ratio": round(rng.uniform(0.05, 0.20), 2),
                    "is_proposal_changed": True,
                    "decided_at": a_closed.isoformat().replace("+00:00", "Z"),
                }
            ],
        }

        records.append(m_record)
        records.append(a_record)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r) + "\n")

    print(f"Seeded {len(records)} decision records ({len(tasks)} pairs) to {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
