#!/usr/bin/env python3
"""Compare three rules for the model half of the authority check over the windows of a message.

- `pooled`: the probability of a sensitive intent in the pooled distribution (Window Voting as
  first approved).
- `max`: the highest probability of a sensitive intent in any window (the revision).
- `noisy_or`: `1 - prod(1 - p)` over the windows, for each sensitive intent.

The script reads only the validation sets of `data/intent/` that its configuration names, never
`data/benchmarks/` (DATA-25, DATA-28). It prints and writes counts only, never a message
(LOG-29). It needs the `ai-service` environment with its `torch` group, and a release folder that
holds the model and the routing configuration of the configured release:

    uv run --project ai-service --group torch python eval/scripts/authority_window_rules.py \
        --release-folder <folder of the release> \
        --output eval/scripts/authority_window_rules.report.json

See the Window Voting design, Revision: authority check over windows.
"""

# A command-line script: it prints its progress, seeds a sampler, and asks git for the commit.
# ruff: noqa: T201, S311, S607
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import random
import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ai-service"))

from transformers import AutoTokenizer  # noqa: E402

from app.intent import IntentDistribution  # noqa: E402
from app.intent.adapters.distilbert_model import load_distilbert_classifier  # noqa: E402
from app.intent.adapters.model_artifact import ModelArtifact  # noqa: E402
from app.intent.domain import distribution_from_logits, split_windows  # noqa: E402
from app.suggestions.domain import IntentName, RoutingConfiguration  # noqa: E402
from app.suggestions.domain.routing_rules import requires_authority  # noqa: E402

RULES = ("pooled", "max", "noisy_or")
_BATCH = 32


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--config", type=Path, default=Path(__file__).with_name("authority_window_rules.json")
    )
    parser.add_argument("--release-folder", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    return parser.parse_args()


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git_commit() -> str:
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.strip()
    dirty = subprocess.run(
        ["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.strip()
    return f"{head}{'-dirty' if dirty else ''}"


def read_rows(path: Path) -> list[dict[str, str | None]]:
    """Read a validation set as rows of `kind`, `intent`, and `text`."""
    if path.suffix == ".jsonl":
        rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
        return [
            {"kind": r["kind"], "intent": r.get("true_intent"), "text": r["text"]} for r in rows
        ]
    with path.open(newline="") as file:
        rows = list(csv.DictReader(file, delimiter="|"))
    if "intent" in rows[0]:
        return [{"kind": "labelled", "intent": r["intent"], "text": r["text"]} for r in rows]
    return [{"kind": "unlabelled", "intent": None, "text": r["text"]} for r in rows]


class Scorer:
    """Score a message under each rule, with the model and the window rules of `ai-service`."""

    def __init__(self, release: Path, routing: dict[str, object]) -> None:
        model_dir = release / "model"
        config = json.loads((model_dir / "config.json").read_text())
        labels = tuple(config["id2label"][str(i)] for i in range(len(config["id2label"])))
        artifact = ModelArtifact(
            version=str(routing["model_version"]),
            directory=model_dir,
            labels=labels,
            max_length=json.loads((model_dir / "artifact.json").read_text())["preprocessing"][
                "max_length"
            ],
            training_data_manifest_sha256="",
            metrics_run_id="",
        )
        self.labels = labels
        self.classifier = load_distilbert_classifier(artifact)
        # The model and tokenizer that the classifier loaded, for the windows alone.
        self.model = self.classifier._model
        self.tokenizer = AutoTokenizer.from_pretrained(model_dir, local_files_only=True)
        self.sensitive = tuple(str(label) for label in routing["sensitive_intents"])  # type: ignore[union-attr]
        self.threshold = float(routing["sensitive_intent_min_probability"])  # type: ignore[arg-type]
        self.configuration = RoutingConfiguration(
            version=str(routing["version"]),
            model_version=str(routing["model_version"]),
            min_top_probability=float(routing["min_top_probability"]),  # type: ignore[arg-type]
            min_top_two_gap=float(routing["min_top_two_gap"]),  # type: ignore[arg-type]
            rerank_weight=float(routing["rerank_weight"]),  # type: ignore[arg-type]
            high_band_min_probability=float(routing["high_band_min_probability"]),  # type: ignore[arg-type]
            sensitive_intents=frozenset(IntentName(label) for label in self.sensitive),
            sensitive_intent_min_probability=self.threshold,
            sensitive_terms=(),
        )

    def _encode(self, text: str) -> Sequence[int]:
        return self.tokenizer.encode(text, add_special_tokens=False, verbose=False)

    def _windows(self, windows: Sequence[Sequence[int]]) -> list[IntentDistribution]:
        out: list[IntentDistribution] = []
        tok = self.tokenizer
        for start in range(0, len(windows), _BATCH):
            ids = [
                [tok.cls_token_id, *w, tok.sep_token_id] for w in windows[start : start + _BATCH]
            ]
            inputs = tok.pad({"input_ids": ids}, padding=True, return_tensors="pt")
            for logits in self.model(**inputs).logits.tolist():
                out.append(distribution_from_logits(logits, self.labels))
        return out

    def score(self, message: str) -> dict[str, float]:
        """Return the highest sensitive score under each rule, and the number of windows."""
        served = self.classifier.classify(message)
        windows = split_windows(message, self._encode)
        if len(windows) <= 1:
            value = max(served.probability_of(label) for label in self.sensitive)
            scores = {"pooled": value, "max": value, "noisy_or": value, "windows": 1.0}
        else:
            each = self._windows(windows)
            scores = {
                "pooled": max(served.probability_of(label) for label in self.sensitive),
                "max": max(d.probability_of(label) for d in each for label in self.sensitive),
                "noisy_or": max(
                    1 - math.prod(1 - d.probability_of(label) for d in each)
                    for label in self.sensitive
                ),
                "windows": float(len(windows)),
            }
        # The revision is what `ai-service` serves: its flag must equal the `max` rule.
        served_flag = requires_authority(message, served, None, self.configuration)
        if served_flag != (scores["max"] >= self.threshold):
            message = "The served authority check differs from the max rule."
            raise SystemExit(message)
        return scores

    def flagged(self, scores: dict[str, float], rule: str) -> bool:
        return scores[rule] >= self.threshold


def as_sentence(text: str) -> str:
    text = text.strip()
    return text if text[-1:] in ".!?" else f"{text}."


def counts(
    items: Sequence[dict[str, float]], test: Callable[[dict[str, float], str], bool]
) -> dict[str, int]:
    return {rule: sum(test(s, rule) for s in items) for rule in RULES}


def main() -> None:
    args = parse_args()
    config = json.loads(args.config.read_text())
    routing_path = args.release_folder / "routing/routing.json"
    routing = json.loads(routing_path.read_text())
    manifest = json.loads((args.release_folder / "release-manifest.json").read_text())
    if manifest["release_id"] != config["release_id"]:
        message = "The release folder holds another release than the configuration."
        raise SystemExit(message)
    scorer = Scorer(args.release_folder, routing)
    data_files = _data_files(config)
    real, labelled = _score_real(config, data_files, scorer)
    built = _score_built(config, labelled, scorer)
    report = {
        "format": "supportiq-authority-window-rules-report/1",
        "git_commit": git_commit(),
        "config": str(args.config.resolve().relative_to(ROOT)),
        "config_sha256": sha256(args.config),
        "release_id": manifest["release_id"],
        "model_sha256": sha256(args.release_folder / "model/model.safetensors"),
        "routing_version": routing["version"],
        "threshold": scorer.threshold,
        "sensitive_intents": sorted(scorer.sensitive),
        "seed": config["seed"],
        "data_sha256": {name: sha256(path) for name, path in sorted(data_files.items())},
        "real_messages": real,
        "built_messages": built,
        "notes": [
            "Only the model half of the authority check is counted, not the sensitive terms.",
            "Built messages join independent requests: they show a trend, not a rate in service.",
        ],
    }
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(real, indent=2))


def _data_files(config: dict[str, Any]) -> dict[str, Path]:
    return {
        name: ROOT / path
        for group in ("labelled_sets", "multi_sets", "out_of_domain_sets")
        for name, path in config[group].items()
    }


def _score_real(
    config: dict[str, Any], data_files: dict[str, Path], scorer: Scorer
) -> tuple[dict[str, object], list[tuple[str, dict[str, float]]]]:
    sensitive = set(scorer.sensitive)
    labelled: list[tuple[str, dict[str, float]]] = []
    unlabelled: list[dict[str, float]] = []
    out_of_domain: list[dict[str, float]] = []
    for name in config["labelled_sets"]:
        for row in read_rows(data_files[name]):
            text = str(row["text"])
            if row["kind"] == "labelled":
                is_sensitive = float(row["intent"] in sensitive)
                labelled.append((text, {**scorer.score(text), "sensitive": is_sensitive}))
            elif row["kind"] == "multi":
                unlabelled.append(scorer.score(text))
            else:
                out_of_domain.append(scorer.score(text))
    for name in config["multi_sets"]:
        unlabelled += [scorer.score(str(row["text"])) for row in read_rows(data_files[name])]
    for name in config["out_of_domain_sets"]:
        out_of_domain += [scorer.score(str(row["text"])) for row in read_rows(data_files[name])]

    positives = [text for text, s in labelled if s["sensitive"]]
    negatives = [s for _, s in labelled if not s["sensitive"]]
    real = {
        "labelled": len(labelled),
        "labelled_multiwindow": sum(s["windows"] > 1 for _, s in labelled),
        "sensitive": len(positives),
        "sensitive_flagged": counts([s for _, s in labelled if s["sensitive"]], scorer.flagged),
        "not_sensitive": len(negatives),
        "not_sensitive_flagged": counts(negatives, scorer.flagged),
        "multi_request": len(unlabelled),
        "multi_request_flagged": counts(unlabelled, scorer.flagged),
        "out_of_domain": len(out_of_domain),
        "out_of_domain_flagged": counts(out_of_domain, scorer.flagged),
    }
    return real, labelled


def _score_built(
    config: dict[str, Any], labelled: list[tuple[str, dict[str, float]]], scorer: Scorer
) -> dict[str, object]:
    positives = [text for text, s in labelled if s["sensitive"]]

    # Fillers: labelled, not sensitive, no flag alone under any rule. Ground truth by construction.
    fillers = [text for text, s in labelled if not s["sensitive"] and s["max"] < scorer.threshold]
    rng = random.Random(config["seed"])
    built: dict[str, object] = {"sensitive_sources": len(positives), "fillers": len(fillers)}
    for k in config["filler_counts"]:
        row: dict[str, object] = {}
        for position in ("last", "first"):
            scores = []
            for text in positives:
                parts = rng.sample(fillers, k)
                parts = [*parts, text] if position == "last" else [text, *parts]
                scores.append(scorer.score(" ".join(as_sentence(p) for p in parts)))
            row[f"sensitive_{position}_flagged"] = counts(scores, scorer.flagged)
        clean = [
            scorer.score(" ".join(as_sentence(p) for p in rng.sample(fillers, k + 1)))
            for _ in range(config["clean_messages_per_count"])
        ]
        row["clean_flagged"] = counts(clean, scorer.flagged)
        built[str(k)] = row
        print(f"fillers {k}: {row}", flush=True)

    return built


if __name__ == "__main__":
    main()
