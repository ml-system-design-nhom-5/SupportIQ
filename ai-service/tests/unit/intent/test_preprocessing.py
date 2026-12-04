"""Regression tests for DATA-59 placeholder normalization in ai-service."""

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from app.intent import INTENT_LABELS, PLACEHOLDER_TYPES, normalize_placeholders
from app.intent.adapters.distilbert_model import DistilBertClassifier
from app.intent.adapters.model_artifact import ModelArtifact


class _FakeLogits:
    def __init__(self, values: list[list[float]]) -> None:
        self._values = values

    def tolist(self) -> list[list[float]]:
        return self._values


class _FakeOutput:
    def __init__(self, values: list[list[float]]) -> None:
        self.logits = _FakeLogits(values)


class _FakeConfig:
    def __init__(self, labels: tuple[str, ...]) -> None:
        self.id2label = dict(enumerate(labels))


class _FakeClassifier:
    def __init__(self, labels: tuple[str, ...]) -> None:
        self.config = _FakeConfig(labels)

    def __call__(self, **inputs: object) -> _FakeOutput:
        token_count = len(str(inputs.get("text", "")))
        return _FakeOutput([[float(token_count + i) for i in range(len(self.config.id2label))]])

    def eval(self) -> object:
        return self

    def requires_grad_(self, requires_grad: bool) -> object:
        del requires_grad
        return self


class _FakeTokenizer:
    def __init__(self) -> None:
        self.last_text: str | None = None

    def __call__(
        self,
        text: str,
        *,
        max_length: int,
        padding: str,
        truncation: bool,
        return_tensors: str,
    ) -> Mapping[str, object]:
        del max_length, padding, truncation, return_tensors
        self.last_text = text
        return {"text": text}

    cls_token_id = 101
    sep_token_id = 102

    def encode(self, text: str, *, add_special_tokens: bool, verbose: bool) -> list[int]:
        del add_special_tokens, verbose
        return list(range(len(text.split())))

    def pad(
        self,
        encoded_inputs: Mapping[str, Sequence[Sequence[int]]],
        *,
        padding: bool,
        return_tensors: str,
    ) -> Mapping[str, object]:
        # A message of one window never reaches this method.
        del encoded_inputs, padding, return_tensors
        raise NotImplementedError

    def get_vocab(self) -> Mapping[str, int]:
        return {}


def test_numbered_placeholders_map_to_their_type() -> None:
    assert (
        normalize_placeholders("Where is [ORDER_ID_1]? Ask [NAME_12].")
        == "Where is [ORDER_ID]? Ask [NAME]."
    )


def test_text_without_placeholders_is_unchanged() -> None:
    text = "Refund of 5 to 7 days [S1], not [FOO_1]"
    assert normalize_placeholders(text) == text


def test_every_adr_0010_type_is_covered() -> None:
    for kind in PLACEHOLDER_TYPES:
        assert normalize_placeholders(f"[{kind}_3]") == f"[{kind}]"


def test_normalize_placeholders_is_idempotent() -> None:
    sample = "Track [ORDER_ID_1] for [NAME_2] at [EMAIL_12] and [LITERAL_3]"
    once = normalize_placeholders(sample)
    assert normalize_placeholders(once) == once


def test_distilbert_classifier_normalizes_placeholders_before_tokenizing(
    tmp_path: Path,
) -> None:
    tokenizer = _FakeTokenizer()
    model: Any = _FakeClassifier(labels=INTENT_LABELS)
    artifact = ModelArtifact(
        version="fit3-v19",
        directory=tmp_path,
        labels=INTENT_LABELS,
        max_length=64,
        training_data_manifest_sha256="0" * 64,
        metrics_run_id="fit3-v19",
    )
    classifier = DistilBertClassifier(artifact=artifact, tokenizer=tokenizer, model=model)

    dist_numbered = classifier.classify("Track [ORDER_ID_1] for [EMAIL_2]")
    assert tokenizer.last_text == "Track [ORDER_ID] for [EMAIL]"

    dist_canonical = classifier.classify("Track [ORDER_ID] for [EMAIL]")
    assert dist_numbered == dist_canonical
