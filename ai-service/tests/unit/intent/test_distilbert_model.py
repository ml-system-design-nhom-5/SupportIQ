"""The DistilBERT model loads only from its checked artifact and scores every intent.

These tests need torch, so they run only where the `torch` dependency group is installed
(`uv run --locked --group torch pytest -m torch`), and skip elsewhere.
"""

import dataclasses
import importlib
import math
from pathlib import Path
from typing import Any

import pytest

from app.intent import INTENT_LABELS, IntentDistribution, normalize_placeholders
from app.intent.adapters.distilbert_model import load_distilbert_classifier
from app.intent.adapters.model_artifact import ModelArtifact, read_model_artifact
from app.intent.domain import distribution_from_logits, pool_distributions
from app.release.manifest import ReleaseInvalidReason
from tests.unit.release.release_folder import asset_refusal, verified_release
from tests.unit.tiny_models import folder_files, write_classifier

pytestmark = pytest.mark.torch
pytest.importorskip("torch", reason="torch is installed only by the torch group, on Linux")


@pytest.fixture
def artifact(tmp_path: Path) -> ModelArtifact:
    model_folder = tmp_path / "built"
    write_classifier(model_folder, INTENT_LABELS)
    release = verified_release(tmp_path / "release", {"model": folder_files(model_folder, "model")})
    return read_model_artifact(release.asset_files("model"))


def test_the_model_of_an_artifact_scores_every_intent(artifact: ModelArtifact) -> None:
    classifier = load_distilbert_classifier(artifact)

    distribution = classifier.classify("Where is my order? It is late.")

    assert {entry.label for entry in distribution.probabilities} == set(INTENT_LABELS)
    assert math.fsum(entry.probability for entry in distribution.probabilities) == pytest.approx(1)
    assert classifier.classify("Where is my order? It is late.") == distribution


def _head_distribution(artifact: ModelArtifact, message: str) -> IntentDistribution:
    """Classify the first `max_length` tokens of a message, as before Window Voting (raw_head)."""
    transformers: Any = importlib.import_module("transformers")
    tokenizer: Any = transformers.AutoTokenizer.from_pretrained(artifact.directory)
    model: Any = transformers.AutoModelForSequenceClassification.from_pretrained(artifact.directory)
    inputs = tokenizer(
        normalize_placeholders(message),
        max_length=artifact.max_length,
        padding="max_length",
        truncation=True,
        return_tensors="pt",
    )
    (logits,) = model(**inputs).logits.tolist()
    return distribution_from_logits(logits, artifact.labels)


@pytest.mark.parametrize(
    "message",
    [
        "",
        "Where is my order?",
        "  where is   my order [ORDER_ID_1]  ",
        "Refund the card. Thanks!",
        "Hi \u2014 thanks",
        " ".join(["order"] * 36),
    ],
)
def test_a_message_of_one_window_is_classified_exactly_as_raw_head(
    artifact: ModelArtifact, message: str
) -> None:
    classifier = load_distilbert_classifier(artifact)

    assert classifier.classify(message) == _head_distribution(artifact, message)


def test_a_message_of_several_windows_is_pooled_from_its_windows(artifact: ModelArtifact) -> None:
    classifier = load_distilbert_classifier(artifact)
    sentences = ("Where is my order?", "My card is late to the refund.")

    pooled = classifier.classify(" ".join(sentences))

    # Alone, each sentence is one window, so it is classified whole.
    expected = pool_distributions(
        [classifier.classify(sentence) for sentence in sentences], artifact.labels
    )
    for entry in expected.probabilities:
        assert pooled.probability_of(entry.label) == pytest.approx(entry.probability, abs=1e-6)
    for entry in expected.window_peaks:
        assert pooled.highest_probability_of(entry.label) == pytest.approx(
            entry.probability, abs=1e-6
        )


def test_a_message_of_more_windows_than_one_batch_scores_every_intent(
    artifact: ModelArtifact,
) -> None:
    classifier = load_distilbert_classifier(artifact)

    distribution = classifier.classify("order late refund. " * 100 + "card " * 200)

    assert {entry.label for entry in distribution.probabilities} == set(INTENT_LABELS)
    assert math.fsum(entry.probability for entry in distribution.probabilities) == pytest.approx(1)


def test_a_model_whose_label_map_differs_from_the_artifact_is_refused(
    artifact: ModelArtifact,
) -> None:
    swapped = (INTENT_LABELS[1], INTENT_LABELS[0], *INTENT_LABELS[2:])

    error = asset_refusal(
        lambda: load_distilbert_classifier(dataclasses.replace(artifact, labels=swapped))
    )

    assert error.asset == "model"


def test_a_folder_that_lacks_a_file_fails_without_a_download(
    artifact: ModelArtifact, tmp_path: Path
) -> None:
    incomplete = tmp_path / "incomplete"
    incomplete.mkdir()
    for name in ("config.json", "tokenizer.json", "tokenizer_config.json"):
        (incomplete / name).write_bytes((artifact.directory / name).read_bytes())

    error = asset_refusal(
        lambda: load_distilbert_classifier(dataclasses.replace(artifact, directory=incomplete))
    )

    # The unit tests block every socket, so a download would fail with another error.
    assert (error.reason, error.asset) == (ReleaseInvalidReason.ASSET_INVALID, "model")
