"""DistilBERT adapter supporting Hugging Face Hub IDs and local release directories."""

import importlib
import json
import math
from collections.abc import Mapping, Sequence
from contextlib import AbstractContextManager, nullcontext
from pathlib import Path
from typing import Protocol, cast

from transformers import AutoModelForSequenceClassification, AutoTokenizer
from transformers.utils import logging as transformers_logging

from supportiq_benchmark.domain import (
    FetchPolicy,
    IntentName,
    ModelPrediction,
    ScoreKind,
    word_ranks_from_vocab,
)
from supportiq_benchmark.errors import BundleLoadError, TaxonomyMismatchError

__all__ = ("DistilBertAdapter", "load_transformer_model", "silence_transformers_logs")

_DEFAULT_MAX_LENGTH = 64
_BATCH_SIZE = 32
_TENSOR_FORMAT = "pt"
_MIN_TEMPERATURE = 1e-6


class _LogitsTensor(Protocol):
    def tolist(self) -> list[list[float]]: ...


class _SequenceOutput(Protocol):
    logits: _LogitsTensor


class _ModelConfig(Protocol):
    id2label: Mapping[int | str, str]


class _SequenceClassifier(Protocol):
    config: _ModelConfig

    def __call__(self, **inputs: object) -> _SequenceOutput: ...

    def eval(self) -> object: ...

    def requires_grad_(self, requires_grad: bool) -> object: ...


class _BatchTokenizer(Protocol):
    def __call__(
        self,
        text: list[str],
        *,
        max_length: int,
        padding: str,
        truncation: bool,
        return_tensors: str,
    ) -> Mapping[str, object]: ...

    def get_vocab(self) -> Mapping[str, int]: ...


class _PretrainedFactory(Protocol):
    def from_pretrained(
        self,
        pretrained_model_name_or_path: str | Path,
        *,
        local_files_only: bool,
    ) -> object: ...


class _TorchRuntime(Protocol):
    def set_num_threads(self, threads: int) -> None: ...

    def no_grad(self) -> AbstractContextManager[None]: ...


class DistilBertAdapter:
    """Uniform DistilBERT inference wrapper applying fixed temperature scaling."""

    def __init__(
        self,
        tokenizer: _BatchTokenizer,
        model: _SequenceClassifier,
        canonical_to_model_indices: tuple[int, ...],
        *,
        temperature: float,
        max_length: int,
    ) -> None:
        self._tokenizer = tokenizer
        self._model = model
        self._canonical_to_model_indices = canonical_to_model_indices
        self._temperature = max(temperature, _MIN_TEMPERATURE)
        self._max_length = max_length

    def vocabulary_ranks(self) -> Mapping[str, int]:
        """Return WordPiece corpus-frequency ranks for clean alphabetic words."""
        return word_ranks_from_vocab(self._tokenizer.get_vocab())

    @property
    def score_kind(self) -> ScoreKind:
        """DistilBERT outputs full 46-class softmax probability distributions."""
        return ScoreKind.PROBABILITIES

    def classify_batch(
        self,
        messages: Sequence[str],
        labels: tuple[IntentName, ...],
    ) -> tuple[ModelPrediction, ...]:
        """Classify texts in fixed micro-batches without gradients."""
        if not messages:
            return ()
        guard = _torch_no_grad_context()
        predictions: list[ModelPrediction] = []
        with guard:
            for start in range(0, len(messages), _BATCH_SIZE):
                chunk = list(messages[start : start + _BATCH_SIZE])
                inputs = self._tokenizer(
                    chunk,
                    max_length=self._max_length,
                    padding="max_length",
                    truncation=True,
                    return_tensors=_TENSOR_FORMAT,
                )
                logits_rows = self._model(**inputs).logits.tolist()
                for logits in logits_rows:
                    predictions.append(self._prediction_from_logits(logits, labels))
        return tuple(predictions)

    def _prediction_from_logits(
        self,
        logits: Sequence[float],
        labels: tuple[IntentName, ...],
    ) -> ModelPrediction:
        reordered = tuple(float(logits[idx]) for idx in self._canonical_to_model_indices)
        scaled = tuple(logit / self._temperature for logit in reordered)
        max_logit = max(scaled)
        exps = tuple(math.exp(logit - max_logit) for logit in scaled)
        exp_sum = sum(exps)
        probabilities = tuple(value / exp_sum for value in exps)
        best_idx = max(range(len(probabilities)), key=lambda idx: probabilities[idx])
        return ModelPrediction(
            predicted_intent=labels[best_idx],
            probabilities=probabilities,
            score_kind=ScoreKind.PROBABILITIES,
        )


class _LoggingController(Protocol):
    def set_verbosity_error(self) -> None: ...

    def disable_progress_bar(self) -> None: ...


def silence_transformers_logs() -> None:
    """Disable `transformers` verbosity and download progress bars."""
    controller = cast("_LoggingController", transformers_logging)
    controller.set_verbosity_error()
    controller.disable_progress_bar()


def load_transformer_model(
    model_id: str,
    source: str | Path,
    canonical_labels: tuple[IntentName, ...],
    *,
    cpu_threads: int,
    fetch_policy: FetchPolicy,
) -> tuple[DistilBertAdapter, tuple[str, ...]]:
    """Load DistilBERT weights, validate 46-intent mapping, and read optional metadata."""
    _configure_torch_threads(cpu_threads)
    resolved_source: str | Path = source
    if isinstance(source, Path) and not source.is_dir():
        raise BundleLoadError.missing_model_folder(model_id, source)
    cache_only = fetch_policy is FetchPolicy.CACHE_ONLY

    try:
        tokenizer = cast(
            "_BatchTokenizer",
            cast("_PretrainedFactory", AutoTokenizer).from_pretrained(
                resolved_source,
                local_files_only=cache_only,
            ),
        )
        model = cast(
            "_SequenceClassifier",
            cast("_PretrainedFactory", AutoModelForSequenceClassification).from_pretrained(
                resolved_source,
                local_files_only=cache_only,
            ),
        )
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, ImportError) as error:
        raise BundleLoadError.transformers_load_failed(model_id, str(error)) from error

    model.eval()
    model.requires_grad_(False)
    canonical_to_model_indices = _resolve_label_mapping(
        model_id, model.config.id2label, canonical_labels
    )
    temperature, max_length, training_texts = _read_local_metadata(
        resolved_source if isinstance(resolved_source, Path) else None
    )
    adapter = DistilBertAdapter(
        tokenizer,
        model,
        canonical_to_model_indices,
        temperature=temperature,
        max_length=max_length,
    )
    return (adapter, training_texts)


def _resolve_label_mapping(
    model_id: str,
    raw_id2label: Mapping[int | str, str],
    canonical_labels: tuple[IntentName, ...],
) -> tuple[int, ...]:
    index_by_label: dict[str, int] = {}
    for raw_key, raw_label in raw_id2label.items():
        index_by_label[str(raw_label).strip().lower()] = int(raw_key)

    missing = [label for label in canonical_labels if label.lower() not in index_by_label]
    if missing:
        raise TaxonomyMismatchError.missing_labels(model_id, len(missing), str(missing[0]))
    if len(index_by_label) != len(canonical_labels):
        raise TaxonomyMismatchError.label_count_mismatch(
            model_id,
            len(canonical_labels),
            len(index_by_label),
        )
    return tuple(index_by_label[label.lower()] for label in canonical_labels)


def _read_local_metadata(model_dir: Path | None) -> tuple[float, int, tuple[str, ...]]:
    if model_dir is None:
        return (1.0, _DEFAULT_MAX_LENGTH, ())
    temperature = 1.0
    max_length = _DEFAULT_MAX_LENGTH
    cal_path = model_dir / "calibration_manifest.json"
    if cal_path.is_file():
        cal = cast("dict[str, object]", json.loads(cal_path.read_text(encoding="utf-8")))
        raw_temp = cal.get("temperature")
        if isinstance(raw_temp, (int, float)):
            temperature = float(raw_temp)
        raw_max_len = cal.get("max_length")
        if isinstance(raw_max_len, int) and raw_max_len > 0:
            max_length = raw_max_len

    tok_path = model_dir / "tokenizer_config.json"
    if tok_path.is_file() and max_length == _DEFAULT_MAX_LENGTH:
        tok = cast("dict[str, object]", json.loads(tok_path.read_text(encoding="utf-8")))
        tok_max = tok.get("max_length")
        if isinstance(tok_max, int) and tok_max > 0:
            max_length = tok_max

    return (temperature, max_length, _read_optional_training_texts(model_dir))


def _read_optional_training_texts(model_dir: Path) -> tuple[str, ...]:
    ids_path = model_dir / "train_sample_ids.json"
    if not ids_path.is_file():
        return ()
    raw = json.loads(ids_path.read_text(encoding="utf-8"))
    if isinstance(raw, list):
        entries = cast("list[object]", raw)
        return tuple(str(entry) for entry in entries if isinstance(entry, str) and " " in entry)
    return ()


def _configure_torch_threads(cpu_threads: int) -> None:
    try:
        torch_mod = cast("_TorchRuntime", importlib.import_module("torch"))
    except ModuleNotFoundError as error:
        raise BundleLoadError.torch_missing() from error
    torch_mod.set_num_threads(cpu_threads)


def _torch_no_grad_context() -> AbstractContextManager[None]:
    try:
        torch_mod = cast("_TorchRuntime", importlib.import_module("torch"))
    except ModuleNotFoundError:
        return nullcontext()
    return torch_mod.no_grad()
