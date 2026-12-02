"""Unit tests for dataset loaders, restricted baseline unpickling, and CLI entrypoint."""

import importlib
import json
import shutil
import sys
import types
from collections.abc import Mapping, Sequence
from contextlib import AbstractContextManager, nullcontext
from pathlib import Path
from typing import Protocol, cast

import pytest

from supportiq_benchmark.adapters import (
    find_baseline_model_dir,
    load_bitext_holdout_suite,
    load_canonical_labels,
    load_gate_reference,
    load_intent_v2_suite,
    load_legacy_baseline_model,
    load_transformer_model,
    resolve_baselines_root,
)
from supportiq_benchmark.composition_root import main as cli_main
from supportiq_benchmark.domain import FetchPolicy, IntentName, PlaceholderMode, ScoreKind
from supportiq_benchmark.errors import (
    BenchmarkConfigError,
    BundleLoadError,
    ChecksumMismatchError,
    TaxonomyMismatchError,
)

REPO_ROOT = Path(__file__).resolve().parents[4]
CANONICAL_LABEL_COUNT = 46
V2_CLEAN_COUNT = 164
V2_NOISE_COUNT = 480
V2_OOS_COUNT = 72
BITEXT_TEST_ROWS = 2
ZERO_INT = 0
ONE_FLOAT = 1.0
TWO_INT = 2
EXPECTED_ESC_PASSED = 25
EXPECTED_ESC_TOTAL = 26
EXPECTED_GUARD_PASSED = 11
EXPECTED_GUARD_TOTAL = 12
EXPECTED_LLM_CALLS = 0
EXIT_SUCCESS = 0
EXIT_ERROR = 2
JOBLIB_ZLIB_LEVEL = 3
TRAINING_SAMPLE_COPIES = 3


class _TextVectorizer(Protocol):
    def fit_transform(self, raw_documents: Sequence[str]) -> object: ...


class _SklearnEstimator(Protocol):
    def fit(self, features: object, targets: Sequence[str]) -> object: ...


class _VectorizerFactory(Protocol):
    def __call__(self) -> _TextVectorizer: ...


class _EstimatorFactory(Protocol):
    def __call__(self) -> _SklearnEstimator: ...


class _JoblibModule(Protocol):
    def dump(self, value: object, filename: str | Path, *, compress: int = 0) -> object: ...


class _StubIntentModelBundle:
    """Module-level pickle stub simulating deleted `pipeline.training.artifacts` classes."""

    def __init__(self, vectorizer: object, classifier: object) -> None:
        self.vectorizer = vectorizer
        self.classifier = classifier


def _dump_sklearn_bundle(
    bundle_path: Path,
    label_texts: Sequence[IntentName],
    *,
    estimator_module: str,
    estimator_name: str,
    wrap_in_legacy_pipeline_class: bool,
    compress: int,
) -> None:
    vec_cls = cast(
        "_VectorizerFactory",
        importlib.import_module("sklearn.feature_extraction.text").TfidfVectorizer,
    )
    est_cls = cast(
        "_EstimatorFactory",
        getattr(importlib.import_module(estimator_module), estimator_name),
    )
    joblib_mod = cast("_JoblibModule", importlib.import_module("joblib"))

    vectorizer = vec_cls()
    estimator = est_cls()
    corpus = [
        f"customer support query about {label.replace('_', ' ')}" for label in label_texts
    ] * TRAINING_SAMPLE_COPIES
    targets = [str(label) for label in label_texts] * TRAINING_SAMPLE_COPIES
    features = vectorizer.fit_transform(corpus)
    estimator.fit(features, targets)

    bundle_path.parent.mkdir(parents=True, exist_ok=True)
    if not wrap_in_legacy_pipeline_class:
        payload = {"vectorizer": vectorizer, "estimator": estimator}
        joblib_mod.dump(payload, bundle_path, compress=compress)
        return

    # Emulate deleted `pipeline.training.artifacts` during dump, then remove fake modules.
    pkg_pipeline = types.ModuleType("pipeline")
    pkg_training = types.ModuleType("pipeline.training")
    mod_artifacts = types.ModuleType("pipeline.training.artifacts")

    original_module = _StubIntentModelBundle.__module__
    _StubIntentModelBundle.__module__ = "pipeline.training.artifacts"
    mod_artifacts.__dict__["_StubIntentModelBundle"] = _StubIntentModelBundle
    sys.modules["pipeline"] = pkg_pipeline
    sys.modules["pipeline.training"] = pkg_training
    sys.modules["pipeline.training.artifacts"] = mod_artifacts
    try:
        wrapped = _StubIntentModelBundle(vectorizer, estimator)
        joblib_mod.dump(wrapped, bundle_path, compress=compress)
    finally:
        _StubIntentModelBundle.__module__ = original_module
        for mod_name in ("pipeline.training.artifacts", "pipeline.training", "pipeline"):
            sys.modules.pop(mod_name, None)


def _create_tampered_v2_repo(target_root: Path) -> None:
    schema_dst = target_root / "contracts" / "schemas"
    schema_dst.mkdir(parents=True, exist_ok=True)
    shutil.copy2(
        REPO_ROOT / "contracts" / "schemas" / "IntentLabel.yaml",
        schema_dst / "IntentLabel.yaml",
    )

    v2_src = REPO_ROOT / "data" / "benchmarks" / "intent" / "v2"
    v2_dst = target_root / "data" / "benchmarks" / "intent" / "v2"
    shutil.copytree(v2_src, v2_dst)
    (v2_dst / "cases.jsonl").write_text('{"corrupted": true}\n', encoding="utf-8")


def test_load_canonical_labels_and_v2_suite_match_frozen_counts() -> None:
    labels = load_canonical_labels(REPO_ROOT)
    assert len(labels) == CANONICAL_LABEL_COUNT

    raw_suite = load_intent_v2_suite(REPO_ROOT, placeholder_mode=PlaceholderMode.RAW)
    normalized_suite = load_intent_v2_suite(REPO_ROOT, placeholder_mode=PlaceholderMode.TYPE_ONLY)

    assert len(raw_suite.cases) == V2_CLEAN_COUNT
    assert len(raw_suite.noise_cases) == V2_NOISE_COUNT
    assert len(raw_suite.oos_cases) == V2_OOS_COUNT
    assert len(normalized_suite.cases) == V2_CLEAN_COUNT


def test_load_intent_v2_suite_rejects_checksum_tampering(tmp_path: Path) -> None:
    _create_tampered_v2_repo(tmp_path)
    with pytest.raises(ChecksumMismatchError):
        load_intent_v2_suite(tmp_path, placeholder_mode=PlaceholderMode.RAW)


def test_load_bitext_holdout_suite_normalizes_placeholders_and_validates_schema(
    tmp_path: Path,
) -> None:
    labels = load_canonical_labels(REPO_ROOT)
    valid_csv = tmp_path / "bitext_holdout.csv"
    valid_csv.write_text(
        "instruction,intent\n"
        "Where is order [ORDER_NUMBER_1]?,track_order\n"
        "Please help cancel [ORDER_NUMBER_2],cancel_order\n",
        encoding="utf-8",
    )
    suite = load_bitext_holdout_suite(
        valid_csv,
        labels,
        placeholder_mode=PlaceholderMode.TYPE_ONLY,
    )
    assert len(suite.cases) == BITEXT_TEST_ROWS
    assert suite.cases[0].text == "Where is order [ORDER_NUMBER]?"
    assert suite.cases[1].true_intent == IntentName("cancel_order")

    invalid_csv = tmp_path / "missing_cols.csv"
    invalid_csv.write_text("text,label\nhi,track_order\n", encoding="utf-8")
    with pytest.raises(BenchmarkConfigError):
        load_bitext_holdout_suite(invalid_csv, labels, placeholder_mode=PlaceholderMode.RAW)


def test_load_gate_reference_parses_gate_record(tmp_path: Path) -> None:
    gate_path = tmp_path / "gate-run.json"
    gate_payload: Mapping[str, object] = {
        "release_id": "release-2026-12-01-01",
        "outcome": "pass",
        "escalation_cases": {
            "results": [{"passed": True} for _ in range(EXPECTED_ESC_PASSED)] + [{"passed": False}],
        },
        "guardrails": [
            {"tests": EXPECTED_GUARD_TOTAL, "failures": 1, "errors": 0, "skipped": 0},
        ],
        "llm": {"calls": EXPECTED_LLM_CALLS},
    }
    gate_path.write_text(json.dumps(gate_payload), encoding="utf-8")

    summary = load_gate_reference(gate_path)
    assert summary.release_id == "release-2026-12-01-01"
    assert summary.outcome == "pass"
    assert summary.escalation_passed == EXPECTED_ESC_PASSED
    assert summary.escalation_total == EXPECTED_ESC_TOTAL
    assert summary.guardrails_passed == EXPECTED_GUARD_PASSED
    assert summary.guardrails_total == EXPECTED_GUARD_TOTAL
    assert summary.llm_calls == EXPECTED_LLM_CALLS


def test_legacy_baseline_loader_unpickles_deleted_pipeline_classes_and_svm(
    tmp_path: Path,
) -> None:
    labels = load_canonical_labels(REPO_ROOT)
    nb_dir = tmp_path / "artifacts" / "training" / "03-11-2026-00" / "models" / "multinomial_nb"
    _dump_sklearn_bundle(
        nb_dir / "bundle.joblib",
        labels,
        estimator_module="sklearn.naive_bayes",
        estimator_name="MultinomialNB",
        wrap_in_legacy_pipeline_class=True,
        compress=JOBLIB_ZLIB_LEVEL,
    )

    resolved_nb = find_baseline_model_dir(tmp_path, "multinomial_nb")
    assert resolved_nb == nb_dir

    nb_adapter = load_legacy_baseline_model("multinomial_nb", nb_dir, labels)
    assert nb_adapter.score_kind is ScoreKind.PROBABILITIES
    nb_preds = nb_adapter.classify_batch(("  query about   track order\u00a0",), labels)
    assert len(nb_preds) == 1
    assert nb_preds[0].probabilities is not None
    assert len(nb_preds[0].probabilities) == CANONICAL_LABEL_COUNT
    assert sum(nb_preds[0].probabilities) == pytest.approx(ONE_FLOAT)

    svm_dir = tmp_path / "models" / "linear_svm"
    _dump_sklearn_bundle(
        svm_dir / "bundle.joblib",
        labels,
        estimator_module="sklearn.svm",
        estimator_name="LinearSVC",
        wrap_in_legacy_pipeline_class=False,
        compress=ZERO_INT,
    )
    svm_adapter = load_legacy_baseline_model("linear_svm", svm_dir, labels)
    assert svm_adapter.score_kind is ScoreKind.MARGIN_ONLY
    svm_preds = svm_adapter.classify_batch(("track order",), labels)
    assert svm_preds[0].probabilities is None


def test_legacy_baseline_loader_rejects_disallowed_globals_and_taxonomy_mismatch(
    tmp_path: Path,
) -> None:
    labels = load_canonical_labels(REPO_ROOT)
    joblib_mod = cast("_JoblibModule", importlib.import_module("joblib"))

    unsafe_dir = tmp_path / "unsafe"
    unsafe_dir.mkdir(parents=True, exist_ok=True)
    joblib_mod.dump({"blocked": Path("disallowed")}, unsafe_dir / "bundle.joblib")
    with pytest.raises(BundleLoadError, match="disallowed pickle global"):
        load_legacy_baseline_model("multinomial_nb", unsafe_dir, labels)

    mismatch_dir = tmp_path / "mismatch"
    _dump_sklearn_bundle(
        mismatch_dir / "bundle.joblib",
        labels[:TWO_INT],
        estimator_module="sklearn.naive_bayes",
        estimator_name="MultinomialNB",
        wrap_in_legacy_pipeline_class=False,
        compress=ZERO_INT,
    )
    with pytest.raises(TaxonomyMismatchError):
        load_legacy_baseline_model("multinomial_nb", mismatch_dir, labels)


def test_resolve_baselines_root_offline_returns_none_without_cache(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    assert resolve_baselines_root(None, fetch_policy=FetchPolicy.CACHE_ONLY) is None


def test_cli_main_runs_offline_prints_tables_and_writes_json(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("HF_HOME", str(tmp_path / "hf_home"))
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    monkeypatch.setenv("TRANSFORMERS_OFFLINE", "1")

    labels = load_canonical_labels(REPO_ROOT)
    baselines_dir = tmp_path / "baselines"
    _dump_sklearn_bundle(
        baselines_dir / "multinomial_nb" / "bundle.joblib",
        labels,
        estimator_module="sklearn.naive_bayes",
        estimator_name="MultinomialNB",
        wrap_in_legacy_pipeline_class=True,
        compress=ZERO_INT,
    )
    _dump_sklearn_bundle(
        baselines_dir / "linear_svm" / "bundle.joblib",
        labels,
        estimator_module="sklearn.svm",
        estimator_name="LinearSVC",
        wrap_in_legacy_pipeline_class=False,
        compress=ZERO_INT,
    )
    json_out = tmp_path / "out" / "benchmark.json"

    exit_code = cli_main(
        [
            "--repo-root",
            str(REPO_ROOT),
            "--baselines-path",
            str(baselines_dir),
            "--offline",
            "--json-out",
            str(json_out),
        ]
    )

    captured = capsys.readouterr()
    assert exit_code == EXIT_SUCCESS
    assert "Table 1:" in captured.out
    assert "Table 2:" in captured.out
    assert "Table 3:" not in captured.out
    assert "MultinomialNB (03-11)" in captured.out
    assert "LogReg (03-11)" in captured.out
    assert "LinearSVC (03-11)" in captured.out
    assert "MISSING" in captured.out
    assert json_out.is_file()
    parsed = cast("dict[str, object]", json.loads(json_out.read_text(encoding="utf-8")))
    assert "intent_v2" in parsed

    bad_exit = cli_main(
        [
            "--repo-root",
            str(REPO_ROOT),
            "--baselines-path",
            str(baselines_dir),
            "--offline",
            "--bitext-test",
            str(tmp_path / "does_not_exist.csv"),
        ]
    )
    assert bad_exit == EXIT_ERROR


class _FakeTensor:
    def __init__(self, rows: list[list[float]]) -> None:
        self._rows = rows

    def tolist(self) -> list[list[float]]:
        return self._rows


class _FakeSequenceOutput:
    def __init__(self, rows: list[list[float]]) -> None:
        self.logits = _FakeTensor(rows)


class _FakeConfig:
    def __init__(self, id2label: Mapping[int | str, str]) -> None:
        self.id2label = id2label


class _FakeTokenizer:
    def __call__(
        self,
        text: list[str],
        *,
        max_length: int,
        padding: str,
        truncation: bool,
        return_tensors: str,
    ) -> Mapping[str, object]:
        del max_length, padding, truncation, return_tensors
        return {"input_ids": [[1] for _ in text]}


class _FakeClassifierModel:
    def __init__(self, id2label: Mapping[int | str, str], logits_row: list[float]) -> None:
        self.config = _FakeConfig(id2label)
        self._logits_row = logits_row

    def eval(self) -> object:
        return self

    def requires_grad_(self, requires_grad: bool) -> object:
        del requires_grad
        return self

    def __call__(self, **inputs: object) -> _FakeSequenceOutput:
        raw_ids = cast("list[object]", inputs["input_ids"])
        return _FakeSequenceOutput([list(self._logits_row) for _ in raw_ids])


class _FakeAutoTokenizerFactory:
    def from_pretrained(
        self,
        pretrained_model_name_or_path: str | Path,
        *,
        local_files_only: bool,
    ) -> _FakeTokenizer:
        del pretrained_model_name_or_path, local_files_only
        return _FakeTokenizer()


class _FakeAutoModelFactory:
    def __init__(self, id2label: Mapping[int | str, str], logits_row: list[float]) -> None:
        self._id2label = id2label
        self._logits_row = logits_row

    def from_pretrained(
        self,
        pretrained_model_name_or_path: str | Path,
        *,
        local_files_only: bool,
    ) -> _FakeClassifierModel:
        del pretrained_model_name_or_path, local_files_only
        return _FakeClassifierModel(self._id2label, self._logits_row)


def _noop_set_threads(threads: int) -> None:
    del threads


def _noop_no_grad() -> AbstractContextManager[None]:
    return nullcontext()


def _install_fake_torch(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_torch = types.ModuleType("torch")
    fake_torch.__dict__["set_num_threads"] = _noop_set_threads
    fake_torch.__dict__["no_grad"] = _noop_no_grad
    monkeypatch.setitem(sys.modules, "torch", fake_torch)


def test_load_transformer_model_validates_id2label_and_reorders_logits(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_fake_torch(monkeypatch)
    labels = load_canonical_labels(REPO_ROOT)

    with pytest.raises(BundleLoadError):
        load_transformer_model(
            "fit3-v19",
            tmp_path / "missing_dir",
            labels,
            cpu_threads=TWO_INT,
            fetch_policy=FetchPolicy.CACHE_ONLY,
        )

    transformer_mod = importlib.import_module("supportiq_benchmark.adapters.transformer_adapter")
    monkeypatch.setattr(transformer_mod, "AutoTokenizer", _FakeAutoTokenizerFactory())

    bad_id2label: Mapping[int | str, str] = {0: "LABEL_0", 1: "LABEL_1"}
    monkeypatch.setattr(
        transformer_mod,
        "AutoModelForSequenceClassification",
        _FakeAutoModelFactory(bad_id2label, [0.0, 1.0]),
    )
    model_dir = tmp_path / "hf_local"
    model_dir.mkdir(parents=True, exist_ok=True)
    with pytest.raises(TaxonomyMismatchError):
        load_transformer_model(
            "abdulmuinnn/supportpilot-distilbert",
            model_dir,
            labels,
            cpu_threads=TWO_INT,
            fetch_policy=FetchPolicy.CACHE_ONLY,
        )

    reversed_labels = tuple(reversed(labels))
    permuted_id2label: Mapping[int | str, str] = {
        idx: str(label) for idx, label in enumerate(reversed_labels)
    }
    high_logit = 10.0
    logits_row = [high_logit] + [0.0 for _ in range(CANONICAL_LABEL_COUNT - 1)]
    (model_dir / "calibration_manifest.json").write_text(
        json.dumps({"temperature": 2.0, "max_length": 48}),
        encoding="utf-8",
    )
    (model_dir / "train_sample_ids.json").write_text(
        json.dumps(["where is my order right now"]),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        transformer_mod,
        "AutoModelForSequenceClassification",
        _FakeAutoModelFactory(permuted_id2label, logits_row),
    )

    adapter, training_texts = load_transformer_model(
        "fit3-v19",
        model_dir,
        labels,
        cpu_threads=TWO_INT,
        fetch_policy=FetchPolicy.CACHE_ONLY,
    )
    assert adapter.score_kind is ScoreKind.PROBABILITIES
    assert len(training_texts) == 1
    preds = adapter.classify_batch(("check order",), labels)
    assert len(preds) == 1
    assert preds[0].predicted_intent == reversed_labels[0]
    assert preds[0].probabilities is not None
    assert sum(preds[0].probabilities) == pytest.approx(ONE_FLOAT)
