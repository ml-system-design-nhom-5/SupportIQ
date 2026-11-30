"""Unit tests for intent probability temperature scaling and calibration math."""

import math
from pathlib import Path

import pytest

from app.intent import IntentModelError
from app.intent.adapters.model_artifact import read_model_artifact
from app.intent.domain import distribution_from_logits
from tests.unit.release.release_folder import ARTIFACT_DOCUMENT, json_file, verified_release

LABELS = ("track_order", "request_refund", "human_agent")


def test_temperature_one_is_identical_to_unscaled_softmax() -> None:
    logits = [0.0, math.log(3.0), 0.0]
    dist_default = distribution_from_logits(logits, LABELS)
    dist_t1 = distribution_from_logits(logits, LABELS, temperature=1.0)

    assert [p.probability for p in dist_default.probabilities] == pytest.approx(
        [p.probability for p in dist_t1.probabilities]
    )


def test_higher_temperature_smooths_distribution() -> None:
    logits = [0.0, 3.0, 0.0]
    dist_t1 = distribution_from_logits(logits, LABELS, temperature=1.0)
    dist_t2 = distribution_from_logits(logits, LABELS, temperature=2.0)

    # Highest probability is lower under higher temperature (closer to uniform)
    top_t1 = dist_t1.probabilities[0].probability
    top_t2 = dist_t2.probabilities[0].probability
    assert top_t2 < top_t1
    assert dist_t2.probabilities[0].label == "request_refund"
    assert math.fsum(p.probability for p in dist_t2.probabilities) == pytest.approx(1.0)


def test_lower_temperature_sharpens_distribution() -> None:
    logits = [0.0, 3.0, 0.0]
    dist_t1 = distribution_from_logits(logits, LABELS, temperature=1.0)
    dist_t_sharp = distribution_from_logits(logits, LABELS, temperature=0.5)

    # Highest probability is higher under low temperature (sharper)
    top_t1 = dist_t1.probabilities[0].probability
    top_sharp = dist_t_sharp.probabilities[0].probability
    assert top_sharp > top_t1
    assert math.fsum(p.probability for p in dist_t_sharp.probabilities) == pytest.approx(1.0)


@pytest.mark.parametrize("invalid_t", [0.0, -1.0, -0.01, math.nan, math.inf])
def test_invalid_temperature_raises_error(invalid_t: float) -> None:
    logits = [1.0, 2.0, 3.0]
    with pytest.raises(IntentModelError):
        distribution_from_logits(logits, LABELS, temperature=invalid_t)


def test_artifact_with_valid_temperature_calibration(tmp_path: Path) -> None:
    artifact_doc = dict(ARTIFACT_DOCUMENT)
    artifact_doc["calibration"] = {
        "method": "temperature_scaling",
        "temperature": 1.18,
        "ece": 0.035,
    }
    files = verified_release(
        tmp_path,
        {"model": {"model/artifact.json": json_file(artifact_doc)}},
    ).asset_files("model")

    artifact = read_model_artifact(files)
    assert artifact.temperature == pytest.approx(1.18)


def test_artifact_with_null_calibration_leaves_temperature_none(tmp_path: Path) -> None:
    artifact_doc = dict(ARTIFACT_DOCUMENT)
    artifact_doc["calibration"] = None
    files = verified_release(
        tmp_path,
        {"model": {"model/artifact.json": json_file(artifact_doc)}},
    ).asset_files("model")

    artifact = read_model_artifact(files)
    assert artifact.temperature is None
