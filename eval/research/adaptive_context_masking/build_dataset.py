"""Validate and freeze the 240-message synthetic evaluation dataset.

Ground-truth labels and semantic annotations are written to `labels.jsonl`,
completely separate from `texts.jsonl` (which is the only file masking reads).
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path

from transformers import AutoTokenizer

EXPERIMENT_DIR = Path(__file__).resolve().parent
REPO_ROOT = EXPERIMENT_DIR.parent.parent
sys.path.insert(0, str(EXPERIMENT_DIR))

from data_part1 import RECORDS_PART1  # noqa: E402
from data_part2 import RECORDS_PART2  # noqa: E402

IN_SCOPE_INTENTS = frozenset(
    {
        "track_order",
        "cancel_order",
        "delivery_time",
        "delivery_issue",
        "shipping_costs",
        "return_policy",
        "return_product",
        "refund_policy",
        "request_refund",
        "refund_status",
        "payment_issue",
        "human_agent",
    }
)
SENSITIVE_INTENTS = frozenset(
    {"cancel_order", "request_refund", "return_product", "payment_issue", "human_agent"}
)

PLACEHOLDER_TYPES = (
    "NAME",
    "EMAIL",
    "PHONE",
    "CARD",
    "ADDRESS",
    "ORDER_ID",
    "TRACKING_ID",
    "TRANSACTION_ID",
    "LITERAL",
)
_NUMBERED_PH = re.compile(r"\[(" + "|".join(PLACEHOLDER_TYPES) + r")_[1-9][0-9]{0,2}\]")


def normalize_placeholders(text: str) -> str:
    return _NUMBERED_PH.sub(lambda m: f"[{m.group(1)}]", text)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    model_dir = REPO_ROOT / "artifacts" / "models" / "candidates" / "fit3-v19"
    config = json.loads((model_dir / "config.json").read_text(encoding="utf-8"))
    valid_labels = set(config["label2id"].keys())
    tokenizer = AutoTokenizer.from_pretrained(model_dir, local_files_only=True)

    records = RECORDS_PART1 + RECORDS_PART2
    assert len(records) == 240, f"Expected 240 records, got {len(records)}"

    seen_ids: set[str] = set()
    seen_texts: set[str] = set()
    out_dir = EXPERIMENT_DIR / "frozen_dataset"
    out_dir.mkdir(parents=True, exist_ok=True)

    texts_path = out_dir / "texts.jsonl"
    labels_path = out_dir / "labels.jsonl"
    manifest_path = out_dir / "dataset_manifest.json"

    cat_counts: Counter[str] = Counter()
    intent_counts: Counter[str] = Counter()
    bucket_counts: Counter[str] = Counter()
    cat_bucket_counts: Counter[tuple[str, str]] = Counter()
    misleading_bucket_counts: Counter[str] = Counter()

    text_lines: list[str] = []
    label_lines: list[str] = []

    for rec in records:
        rid = str(rec["id"])
        text = str(rec["text"]).strip()
        intent = str(rec["true_intent"])
        category = str(rec["category"])
        has_mh = bool(rec["has_misleading_history"])

        assert rid not in seen_ids, f"Duplicate id: {rid}"
        assert text not in seen_texts, f"Duplicate text: {rid}"
        assert intent in valid_labels, f"Invalid label {intent!r} in {rid}"
        seen_ids.add(rid)
        seen_texts.add(text)

        norm_text = normalize_placeholders(text)
        content_ids = tokenizer.encode(norm_text, add_special_tokens=False)
        content_tokens = len(content_ids)
        total_tokens = content_tokens + 2  # [CLS] + content + [SEP]
        length_bucket = "long_gt_64" if total_tokens > 64 else "short_le_64"

        if category == "misleading_history_short" and length_bucket != "short_le_64":
            raise AssertionError(
                f"{rid} in misleading_history_short exceeded 64 tokens ({total_tokens})"
            )
        if category in {"punctuated_long_intro", "misleading_history_long"} and length_bucket != "long_gt_64":
            raise AssertionError(
                f"{rid} in {category} is not >64 tokens ({total_tokens})"
            )

        cat_counts[category] += 1
        intent_counts[intent] += 1
        bucket_counts[length_bucket] += 1
        cat_bucket_counts[(category, length_bucket)] += 1
        if has_mh:
            misleading_bucket_counts[length_bucket] += 1

        text_lines.append(json.dumps({"id": rid, "text": text}, ensure_ascii=False))
        label_lines.append(
            json.dumps(
                {
                    "id": rid,
                    "true_intent": intent,
                    "intent_group": "in_scope" if intent in IN_SCOPE_INTENTS else "unsupported_neighbor",
                    "category": category,
                    "length_bucket": length_bucket,
                    "distilbert_content_tokens": content_tokens,
                    "distilbert_total_tokens": total_tokens,
                    "has_misleading_history": has_mh,
                    "is_sensitive_intent": intent in SENSITIVE_INTENTS,
                    "required_negations": rec["required_negations"],
                    "required_entities": rec["required_entities"],
                    "required_constraints": rec["required_constraints"],
                    "request_anchor_terms": rec["request_anchor_terms"],
                },
                ensure_ascii=False,
            )
        )

    texts_path.write_text("\n".join(text_lines) + "\n", encoding="utf-8")
    labels_path.write_text("\n".join(label_lines) + "\n", encoding="utf-8")

    manifest = {
        "total_messages": len(records),
        "texts_sha256": sha256_file(texts_path),
        "labels_sha256": sha256_file(labels_path),
        "category_counts": dict(sorted(cat_counts.items())),
        "length_bucket_counts": dict(sorted(bucket_counts.items())),
        "category_by_length_bucket": {
            f"{cat}__{bkt}": cnt for (cat, bkt), cnt in sorted(cat_bucket_counts.items())
        },
        "misleading_history_by_length_bucket": dict(sorted(misleading_bucket_counts.items())),
        "intent_counts": dict(sorted(intent_counts.items())),
        "in_scope_count": sum(c for k, c in intent_counts.items() if k in IN_SCOPE_INTENTS),
        "unsupported_neighbor_count": sum(
            c for k, c in intent_counts.items() if k not in IN_SCOPE_INTENTS
        ),
    }
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
