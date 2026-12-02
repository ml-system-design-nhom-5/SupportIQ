"""Restricted loader for archived `pipeline/` scikit-learn baseline bundles."""

import bz2
import gzip
import importlib
import io
import json
import lzma
import pickle  # restricted Unpickler allow-list for verified baseline bundles
import unicodedata
import zlib
from collections import deque
from collections.abc import Sequence
from pathlib import Path
from typing import IO, Protocol, cast

from joblib.numpy_pickle import NumpyUnpickler

from supportiq_benchmark.domain import (
    IntentName,
    ModelPrediction,
    ScoreKind,
)
from supportiq_benchmark.errors import BundleLoadError, TaxonomyMismatchError

__all__ = ("SklearnBaselineAdapter", "find_baseline_model_dir", "load_legacy_baseline_model")

_GZIP_MAGIC = b"\x1f\x8b"
_BZ2_MAGIC = b"BZh"
_LZMA_MAGIC = b"\xfd7zXZ\x00"
_ZLIB_MAGIC_PREFIX = 0x78
_SLOTS_STATE_TUPLE_LEN = 2
_ALLOWED_BUILTINS = frozenset(
    {
        "builtins.bytearray",
        "builtins.dict",
        "builtins.frozenset",
        "builtins.list",
        "builtins.set",
        "builtins.slice",
        "builtins.tuple",
    }
)
_ALLOWED_EXACT_GLOBALS = frozenset(
    {
        "_codecs.encode",
        "collections.OrderedDict",
        "collections.defaultdict",
        "copyreg._reconstructor",
        "joblib.numpy_pickle.NDArrayWrapper",
        "joblib.numpy_pickle.NumpyArrayWrapper",
        "joblib.numpy_pickle.ZNDArrayWrapper",
    }
)
_ALLOWED_PREFIXES = ("numpy.", "scipy.", "sklearn.")
_MAX_INSPECTION_DEPTH = 5


class _MatrixTransform(Protocol):
    def transform(self, raw_documents: Sequence[str]) -> object: ...


class _Estimator(Protocol):
    classes_: Sequence[str]

    def predict(self, features: object) -> Sequence[str]: ...

    def predict_proba(self, features: object) -> Sequence[Sequence[float]]: ...


class _PipelinePredictor(Protocol):
    classes_: Sequence[str]

    def predict(self, raw_documents: Sequence[str]) -> Sequence[str]: ...

    def predict_proba(self, raw_documents: Sequence[str]) -> Sequence[Sequence[float]]: ...


class _LegacyPlaceholder:
    """Safe placeholder receiving pickled attributes from deleted `pipeline.*` classes."""

    def __setstate__(self, state: object) -> None:
        if isinstance(state, dict):
            self.__dict__.update(cast("dict[str, object]", state))
            return
        if isinstance(state, tuple):
            state_items = cast("tuple[object, ...]", state)
            if len(state_items) == _SLOTS_STATE_TUPLE_LEN and isinstance(state_items[1], dict):
                self.__dict__.update(cast("dict[str, object]", state_items[1]))


def _make_legacy_class(class_name: str) -> type[_LegacyPlaceholder]:
    return type(class_name, (_LegacyPlaceholder,), {})


class _RestrictedBaselineUnpickler(NumpyUnpickler):
    """Allow-listed unpickler remapping `pipeline.*` classes without arbitrary code execution."""

    def __init__(self, model_id: str, filename: str, file_handle: IO[bytes]) -> None:
        super().__init__(filename, file_handle, "auto")
        self._model_id = model_id

    def find_class(self, module: str, name: str) -> object:
        full_name = f"{module}.{name}"
        if module.startswith("pipeline."):
            return _make_legacy_class(name)
        is_allowed = (
            full_name in _ALLOWED_BUILTINS
            or full_name in _ALLOWED_EXACT_GLOBALS
            or any(full_name.startswith(prefix) for prefix in _ALLOWED_PREFIXES)
        )
        if is_allowed:
            return getattr(importlib.import_module(module), name)
        raise BundleLoadError.disallowed_pickle_global(self._model_id, full_name)


class SklearnBaselineAdapter:
    """Adapter serving predictions from unpickled TF-IDF + linear/NB estimators."""

    def __init__(
        self,
        model_id: str,
        vectorizer: _MatrixTransform | None,
        estimator: _Estimator | _PipelinePredictor,
        canonical_labels: tuple[IntentName, ...],
    ) -> None:
        self._model_id = model_id
        self._vectorizer = vectorizer
        self._estimator = estimator
        self._classes = tuple(IntentName(str(label)) for label in estimator.classes_)
        if set(self._classes) != set(canonical_labels) or len(self._classes) != len(
            canonical_labels
        ):
            raise TaxonomyMismatchError.label_count_mismatch(
                model_id,
                len(canonical_labels),
                len(self._classes),
            )
        self._index_by_label = {label: idx for idx, label in enumerate(self._classes)}
        self._canonical_indices = tuple(self._index_by_label[label] for label in canonical_labels)
        self._has_proba = hasattr(estimator, "predict_proba")

    @property
    def score_kind(self) -> ScoreKind:
        """Report whether the underlying sklearn estimator produces true probabilities."""
        return ScoreKind.PROBABILITIES if self._has_proba else ScoreKind.MARGIN_ONLY

    def classify_batch(
        self,
        messages: Sequence[str],
        labels: tuple[IntentName, ...],
    ) -> tuple[ModelPrediction, ...]:
        """Normalize Unicode NFKC/whitespace identically to training and predict intents."""
        del labels
        normalized = tuple(_normalize_text(message) for message in messages)
        if not normalized:
            return ()
        predicted_raw, raw_proba_rows = self._predict_raw_and_proba(normalized)
        if raw_proba_rows is None:
            return tuple(
                ModelPrediction(
                    predicted_intent=IntentName(str(predicted)),
                    probabilities=None,
                    score_kind=ScoreKind.MARGIN_ONLY,
                )
                for predicted in predicted_raw
            )

        predictions: list[ModelPrediction] = []
        for predicted, row in zip(predicted_raw, raw_proba_rows, strict=True):
            reordered = tuple(float(row[src_idx]) for src_idx in self._canonical_indices)
            total = sum(reordered)
            calibrated = tuple(prob / total for prob in reordered) if total > 0.0 else reordered
            predictions.append(
                ModelPrediction(
                    predicted_intent=IntentName(str(predicted)),
                    probabilities=calibrated,
                    score_kind=ScoreKind.PROBABILITIES,
                )
            )
        return tuple(predictions)

    def _predict_raw_and_proba(
        self,
        normalized: tuple[str, ...],
    ) -> tuple[Sequence[str], Sequence[Sequence[float]] | None]:
        if self._vectorizer is None:
            pipeline_model = cast("_PipelinePredictor", self._estimator)
            proba_rows = pipeline_model.predict_proba(normalized) if self._has_proba else None
            return (pipeline_model.predict(normalized), proba_rows)
        features = self._vectorizer.transform(normalized)
        estimator_model = cast("_Estimator", self._estimator)
        proba_rows = estimator_model.predict_proba(features) if self._has_proba else None
        return (estimator_model.predict(features), proba_rows)


def find_baseline_model_dir(root_dir: Path, model_id: str) -> Path | None:
    """Resolve `<model_id>/bundle.joblib` under archived or nested extraction layouts."""
    candidates = (
        root_dir / "artifacts" / "training" / "03-11-2026-00" / "models" / model_id,
        root_dir / "03-11-2026-00" / "models" / model_id,
        root_dir / "models" / model_id,
        root_dir / model_id,
    )
    for candidate in candidates:
        if (candidate / "bundle.joblib").is_file():
            return candidate
    nested_matches = sorted(
        (
            bundle_path.parent
            for bundle_path in root_dir.rglob("bundle.joblib")
            if bundle_path.parent.name == model_id
        ),
        key=lambda parent: len(parent.parts),
    )
    return nested_matches[0] if nested_matches else None


def load_legacy_baseline_model(
    model_id: str,
    model_dir: Path,
    canonical_labels: tuple[IntentName, ...],
) -> SklearnBaselineAdapter:
    """Safely unpickle `bundle.joblib` and validate its `model_card.json` if present."""
    bundle_path = model_dir / "bundle.joblib"
    if not bundle_path.is_file():
        raise BundleLoadError.missing_bundle(model_id, model_dir)
    _validate_optional_model_card(model_id, model_dir / "model_card.json")

    loaded = _load_restricted_joblib(model_id, bundle_path)
    pipeline_obj, vectorizer, estimator = _extract_components(loaded)
    if pipeline_obj is not None:
        return SklearnBaselineAdapter(model_id, None, pipeline_obj, canonical_labels)
    if vectorizer is not None and estimator is not None:
        return SklearnBaselineAdapter(model_id, vectorizer, estimator, canonical_labels)
    raise BundleLoadError.missing_components(model_id)


def _validate_optional_model_card(model_id: str, card_path: Path) -> None:
    if not card_path.is_file():
        return
    card = cast("dict[str, object]", json.loads(card_path.read_text(encoding="utf-8")))
    card_model_id = card.get("model_id")
    if isinstance(card_model_id, str) and card_model_id != model_id:
        raise BundleLoadError.model_card_mismatch(model_id, card_model_id)


def _open_decompressed_stream(raw_bytes: bytes) -> IO[bytes]:
    if raw_bytes.startswith(_GZIP_MAGIC):
        return cast("IO[bytes]", gzip.GzipFile(fileobj=io.BytesIO(raw_bytes), mode="rb"))
    if raw_bytes.startswith(_BZ2_MAGIC):
        return cast("IO[bytes]", bz2.BZ2File(io.BytesIO(raw_bytes), mode="rb"))
    if raw_bytes.startswith(_LZMA_MAGIC):
        return cast("IO[bytes]", lzma.LZMAFile(io.BytesIO(raw_bytes), mode="rb"))
    if raw_bytes and raw_bytes[0] == _ZLIB_MAGIC_PREFIX:
        try:
            return io.BytesIO(zlib.decompress(raw_bytes))
        except zlib.error:
            return io.BytesIO(raw_bytes)
    return io.BytesIO(raw_bytes)


def _load_restricted_joblib(model_id: str, bundle_path: Path) -> object:
    raw_bytes = bundle_path.read_bytes()
    with _open_decompressed_stream(raw_bytes) as stream:
        try:
            return _RestrictedBaselineUnpickler(model_id, str(bundle_path), stream).load()
        except BundleLoadError:
            raise
        except (OSError, ValueError, RuntimeError, pickle.UnpicklingError, EOFError) as error:
            raise BundleLoadError.unpickle_failed(model_id, str(error)) from error


def _extract_components(
    root: object,
) -> tuple[_PipelinePredictor | None, _MatrixTransform | None, _Estimator | None]:
    queue: deque[tuple[object, int]] = deque([(root, 0)])
    visited: set[int] = set()
    vectorizer: _MatrixTransform | None = None
    estimator: _Estimator | None = None

    while queue:
        node, depth = queue.popleft()
        if id(node) in visited or depth > _MAX_INSPECTION_DEPTH:
            continue
        visited.add(id(node))

        if _is_sklearn_pipeline(node):
            return (cast("_PipelinePredictor", node), None, None)
        if _is_vectorizer(node) and vectorizer is None:
            vectorizer = cast("_MatrixTransform", node)
        elif _is_estimator(node) and estimator is None:
            estimator = cast("_Estimator", node)

        for child in _iter_children(node):
            queue.append((child, depth + 1))

    return (None, vectorizer, estimator)


def _iter_children(node: object) -> Sequence[object]:
    if isinstance(node, dict):
        return tuple(cast("dict[object, object]", node).values())
    if isinstance(node, (tuple, list)):
        return tuple(cast("Sequence[object]", node))
    if hasattr(node, "__dict__"):
        return tuple(vars(node).values())
    return ()


def _is_sklearn_pipeline(node: object) -> bool:
    return (
        not isinstance(node, _LegacyPlaceholder)
        and hasattr(node, "steps")
        and hasattr(node, "predict")
        and hasattr(node, "classes_")
    )


def _is_vectorizer(node: object) -> bool:
    return (
        not isinstance(node, _LegacyPlaceholder)
        and hasattr(node, "transform")
        and hasattr(node, "vocabulary_")
        and not hasattr(node, "predict")
    )


def _is_estimator(node: object) -> bool:
    return (
        not isinstance(node, _LegacyPlaceholder)
        and hasattr(node, "predict")
        and hasattr(node, "classes_")
    )


def _normalize_text(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).split())
