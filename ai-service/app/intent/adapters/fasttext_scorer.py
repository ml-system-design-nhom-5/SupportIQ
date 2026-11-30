"""Runtime FastText auxiliary scorer for adaptive span masking at inference time.

Loads the pre-trained FastText model artifact and scores one incoming message:
predictive entropy and gold-label token importance (leave-one-out). This is the
inference-time counterpart of the offline scorer in `pipeline/training/fasttext_scorer.py`,
adapted to score a single message without fitting (the model is already trained).

Nothing here writes training data or accepts an arbitrary file path from a client.
"""

from __future__ import annotations

import hashlib
import math
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, cast

import fasttext  # type: ignore[import-not-found]

from app.intent.domain import normalize_placeholders

_PROB_FLOOR = 1e-12
_LOO_BATCH_SIZE = 32


class _FastTextModel(Protocol):
    def get_labels(self) -> Sequence[str]: ...
    def get_dimension(self) -> int: ...
    def predict(
        self, text: list[str], k: int = -1
    ) -> tuple[Sequence[Sequence[str]], Sequence[Sequence[float]]]: ...


@dataclass(frozen=True, slots=True)
class FastTextScorerConfig:
    """Configuration for the runtime FastText scorer."""

    word_ngrams: int = 2
    min_count: int = 1


@dataclass(frozen=True, slots=True)
class ScoredMessage:
    """The scored result of one incoming message."""

    tokens: tuple[str, ...]
    predictive_entropy: float
    normalized_entropy: float
    token_importances: tuple[float, ...]
    fasttext_model_version: str


class FastTextScorer:
    """Score one message with the pre-trained FastText auxiliary model.

    Computes predictive entropy from the class distribution and token importance
    via leave-one-out: how much removing each token lowers the gold-label log-probability.
    """

    def __init__(self, model_path: Path, config: FastTextScorerConfig | None = None) -> None:
        """Load the FastText model from `model_path`.

        Args:
            model_path: The folder or file of the FastText model artifact (`fasttext.bin`).
            config: Scorer configuration; defaults when omitted.

        Raises:
            OSError: The model file cannot be read.
            ValueError: The model file is not a valid FastText model.
        """
        self._config = config or FastTextScorerConfig()
        model = cast("_FastTextModel", fasttext.load_model(str(model_path)))  # type: ignore[reportUnknownMemberType]
        self._model = model
        labels = model.get_labels()
        self._label_set: frozenset[str] = frozenset(
            label.removeprefix("__label__") for label in labels
        )
        if not self._label_set or model.get_dimension() <= 0:
            msg = f"Incompatible or empty FastText model at {model_path}"
            raise ValueError(msg)
        self._model_version = self._hash_model_file(model_path)

    @property
    def model_version(self) -> str:
        """The version hash of the loaded FastText model file."""
        return self._model_version

    def _hash_model_file(self, model_path: Path) -> str:
        digest = hashlib.sha256()
        with model_path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(65536), b""):
                digest.update(chunk)
        return digest.hexdigest()[:16]

    def score(
        self,
        text: str,
        gold_label: str | None = None,
        *,
        deadline: float | None = None,
    ) -> tuple[ScoredMessage, str]:
        """Score one message: entropy and token importance for the gold label.

        When `gold_label` is omitted, FastText's own top prediction is used as the
        gold label for token-importance scoring.

        Args:
            text: The pseudonymized customer message. Confidential.
            gold_label: The intent label used to compute token importance; None means
                FastText's top predicted label is used.
            deadline: Optional monotonic timestamp deadline in seconds.

        Returns:
            The scored message and the gold label that importance was computed for.

        Raises:
            TimeoutError: If `deadline` is exceeded before or during scoring.
        """
        cleaned = normalize_placeholders(text)
        tokens = tuple(cleaned.split())
        n = len(tokens)
        if n == 0:
            scored = ScoredMessage(
                tokens=(),
                predictive_entropy=0.0,
                normalized_entropy=0.0,
                token_importances=(),
                fasttext_model_version=self._model_version,
            )
            return scored, gold_label or ""

        _check_deadline(deadline)
        full = self._predict_proba([cleaned])[0]
        predictive_entropy, normalized_entropy = _calculate_entropies(full)

        resolved_label = gold_label
        if resolved_label is None or resolved_label not in self._label_set:
            # Use FastText's own top prediction as the gold label for importance.
            top_label = max(full.items(), key=lambda item: item[1])[0] if full else ""
            resolved_label = top_label if top_label in self._label_set else ""

        importances: tuple[float, ...] = ()
        if resolved_label:
            p_full = max(full.get(resolved_label, _PROB_FLOOR), _PROB_FLOOR)
            log_p_full = math.log(p_full)
            loo_texts = [" ".join((*tokens[:i], *tokens[i + 1 :])) for i in range(n)]
            computed: list[float] = []
            for start in range(0, n, _LOO_BATCH_SIZE):
                _check_deadline(deadline)
                batch = loo_texts[start : start + _LOO_BATCH_SIZE]
                for dist in self._predict_proba(batch):
                    p_loo = max(dist.get(resolved_label, _PROB_FLOOR), _PROB_FLOOR)
                    computed.append(log_p_full - math.log(p_loo))
            _check_deadline(deadline)
            importances = tuple(computed)

        scored = ScoredMessage(
            tokens=tokens,
            predictive_entropy=predictive_entropy,
            normalized_entropy=normalized_entropy,
            token_importances=importances,
            fasttext_model_version=self._model_version,
        )
        return scored, resolved_label

    def _predict_proba(self, texts: list[str]) -> list[dict[str, float]]:
        if not texts:
            return []
        cleaned = [" ".join(text.split()) for text in texts]
        all_labels, all_probs = self._model.predict(cleaned, k=-1)
        return [
            {
                lbl.removeprefix("__label__"): float(prob)
                for lbl, prob in zip(labels, probs, strict=True)
            }
            for labels, probs in zip(all_labels, all_probs, strict=True)
        ]


def _check_deadline(deadline: float | None) -> None:
    if deadline is not None and time.monotonic() > deadline:
        msg = "FastText scoring exceeded masking timeout"
        raise TimeoutError(msg)


def _calculate_entropies(probs: dict[str, float]) -> tuple[float, float]:
    """Compute predictive entropy H(Y|X) and normalized entropy H(Y|X) / log(K) in [0.0, 1.0]."""
    values = [p for p in probs.values() if p > 0.0]
    k = len(values)
    if k <= 1:
        return 0.0, 0.0
    entropy = -sum(p * math.log(p) for p in values)
    norm = min(1.0, max(0.0, entropy / math.log(k)))
    return entropy, norm
