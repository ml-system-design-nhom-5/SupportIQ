"""The DistilBERT intent model of `main`, loaded from the model asset of a release.

The model runs inside the `ai-service` process, on the CPU, and only loads, checks, and
predicts: it never trains (ADR-0011, ADR-0021, DATA-37). It loads only from the folder of its
artifact, never from the network (`local_files_only`, ADR-0018, Egress). The regular-expression
fallback, the `/predict` app, the pinned checksums, and the calibration manifest of `main` are
gone: the release manifest checks every file (DATA-56), and the first release has no
calibration, so the scores are the softmax of the outputs (README.md, Known limits).

This module needs torch, which only the `torch` dependency group installs on Linux, so only the
composition root imports it, and only its own tests, marked `torch`, run it (ADR-0021, Python
and dependencies, statement 2).

A message of several windows is classified by Window Voting. The model, the tokenizer, and
`max_length` stay those of the artifact.
"""

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Protocol, cast

from transformers import AutoModelForSequenceClassification, AutoTokenizer

from app.intent.adapters.model_artifact import ModelArtifact
from app.intent.domain import (
    IntentDistribution,
    distribution_from_logits,
    normalize_placeholders,
    pool_distributions,
    split_windows,
    word_ranks_from_vocab,
)
from app.release import ReleaseInvalidError, ReleaseInvalidReason

_TENSOR_FORMAT = "pt"
# The windows of one model call, so a message of many windows uses bounded memory.
_MAX_BATCH_WINDOWS = 32


class _Logits(Protocol):
    def tolist(self) -> list[list[float]]: ...


class _ClassifierOutput(Protocol):
    logits: _Logits


class _ClassifierConfig(Protocol):
    id2label: Mapping[int, str]


class _Classifier(Protocol):
    config: _ClassifierConfig

    def __call__(self, **inputs: object) -> _ClassifierOutput: ...

    def eval(self) -> object: ...

    def requires_grad_(self, requires_grad: bool) -> object: ...


class _Tokenizer(Protocol):
    cls_token_id: int
    sep_token_id: int

    def __call__(
        self,
        text: str,
        *,
        max_length: int,
        padding: str,
        truncation: bool,
        return_tensors: str,
    ) -> Mapping[str, object]: ...

    def encode(self, text: str, *, add_special_tokens: bool, verbose: bool) -> Sequence[int]: ...

    def pad(
        self,
        encoded_inputs: Mapping[str, Sequence[Sequence[int]]],
        *,
        padding: bool,
        return_tensors: str,
    ) -> Mapping[str, object]: ...

    def get_vocab(self) -> Mapping[str, int]: ...


class _Loader(Protocol):
    def from_pretrained(self, directory: Path, *, local_files_only: bool) -> object: ...


class DistilBertClassifier:
    """Implement the `IntentClassifier` port with the DistilBERT model of a release."""

    def __init__(self, artifact: ModelArtifact, tokenizer: _Tokenizer, model: _Classifier) -> None:
        """Keep the loaded tokenizer and model of one artifact.

        Args:
            artifact: The checked artifact.
            tokenizer: Its tokenizer.
            model: Its model, in evaluation mode and without gradients.
        """
        self._artifact = artifact
        self._tokenizer = tokenizer
        self._model = model

    def vocabulary_ranks(self) -> Mapping[str, int]:
        """Return WordPiece corpus-frequency ranks for clean English words."""
        return word_ranks_from_vocab(self._tokenizer.get_vocab())

    def classify(self, message: str) -> IntentDistribution:
        """Classify one message, by Window Voting when it has several windows.

        A message of one window is classified whole, with the preprocessing of the artifact.

        Args:
            message: The pseudonymized message. Confidential.

        Returns:
            The probability of every intent.

        Raises:
            IntentModelError: The model returned an output that is not a score for every intent.
        """
        windows = split_windows(message, self._content_tokens)
        if len(windows) <= 1:
            return self._classify_whole(message)
        distributions = [
            distribution
            for start in range(0, len(windows), _MAX_BATCH_WINDOWS)
            for distribution in self._classify_windows(windows[start : start + _MAX_BATCH_WINDOWS])
        ]
        return pool_distributions(distributions, self._artifact.labels)

    def _content_tokens(self, text: str) -> Sequence[int]:
        # Not verbose: a sentence over the length of the model is expected, as windows cut it.
        return self._tokenizer.encode(text, add_special_tokens=False, verbose=False)

    def _classify_whole(self, message: str) -> IntentDistribution:
        inputs = self._tokenizer(
            normalize_placeholders(message),
            max_length=self._artifact.max_length,
            padding="max_length",
            truncation=True,
            return_tensors=_TENSOR_FORMAT,
        )
        (distribution,) = self._distributions(inputs)
        return distribution

    def _classify_windows(self, windows: Sequence[Sequence[int]]) -> Sequence[IntentDistribution]:
        tokenizer = self._tokenizer
        sequences = [
            [tokenizer.cls_token_id, *window, tokenizer.sep_token_id] for window in windows
        ]
        inputs = tokenizer.pad(
            {"input_ids": sequences}, padding=True, return_tensors=_TENSOR_FORMAT
        )
        return self._distributions(inputs)

    def _distributions(self, inputs: Mapping[str, object]) -> Sequence[IntentDistribution]:
        temperature = self._artifact.temperature if self._artifact.temperature is not None else 1.0
        return [
            distribution_from_logits(logits, self._artifact.labels, temperature=temperature)
            for logits in self._model(**inputs).logits.tolist()
        ]


def load_distilbert_classifier(artifact: ModelArtifact) -> DistilBertClassifier:
    """Load the model of a checked artifact from its folder only.

    Args:
        artifact: The artifact, which `read_model_artifact` checked.

    Returns:
        The classifier.

    Raises:
        ReleaseInvalidError: The model library cannot load the artifact, or the loaded model
            holds another label map than the artifact.
    """
    try:
        tokenizer = cast(
            "_Tokenizer",
            cast("_Loader", AutoTokenizer).from_pretrained(
                artifact.directory, local_files_only=True
            ),
        )
        model = cast(
            "_Classifier",
            cast("_Loader", AutoModelForSequenceClassification).from_pretrained(
                artifact.directory, local_files_only=True
            ),
        )
    except (OSError, ValueError) as error:
        raise ReleaseInvalidError(ReleaseInvalidReason.ASSET_INVALID, asset="model") from error
    if _labels_of(model) != artifact.labels:
        raise ReleaseInvalidError(ReleaseInvalidReason.ASSET_INVALID, asset="model")
    model.eval()
    # No parameter needs a gradient, so a prediction builds no graph and keeps no memory.
    model.requires_grad_(False)
    return DistilBertClassifier(artifact, tokenizer, model)


def _labels_of(model: _Classifier) -> Sequence[str]:
    id2label = model.config.id2label
    return tuple(id2label[output] for output in sorted(id2label))
