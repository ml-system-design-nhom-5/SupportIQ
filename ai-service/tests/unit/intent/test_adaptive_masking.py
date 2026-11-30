"""Unit tests for runtime FastText adaptive span masking in ai-service."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest

from app.intent.adapters.adaptive_masking import AdaptiveMasking
from app.intent.adapters.fasttext_scorer import ScoredMessage
from app.intent.adapters.span_masking import SpanMaskingConfig, adaptive_span_mask


@dataclass
class _FakeScorer:
    model_version: str = "ft-test-v1"
    entropy: float = 0.4
    pred_entropy: float = 1.2
    importances: tuple[float, ...] | None = None
    should_fail: bool = False
    should_timeout: bool = False

    def score(
        self,
        text: str,
        gold_label: str | None = None,
        *,
        deadline: float | None = None,
    ) -> tuple[ScoredMessage, str]:
        del deadline
        if self.should_timeout:
            msg = "FastText scoring exceeded masking timeout"
            raise TimeoutError(msg)
        if self.should_fail:
            msg = "fasttext predict crashed"
            raise RuntimeError(msg)
        tokens = tuple(text.split())
        imps = self.importances if self.importances is not None else tuple(0.01 for _ in tokens)
        return (
            ScoredMessage(
                tokens=tokens,
                predictive_entropy=self.pred_entropy,
                normalized_entropy=self.entropy,
                token_importances=imps,
                fasttext_model_version=self.model_version,
            ),
            gold_label or "track_order",
        )


def test_from_settings_none_disables_masking() -> None:
    masker = AdaptiveMasking.from_settings(None)
    assert not masker.enabled
    result = masker.mask("Where is my order?")
    assert result.execution_status == "NOT_CONFIGURED"
    assert not result.executed
    assert result.masked_text == "Where is my order?"


def test_from_settings_missing_artifact_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        AdaptiveMasking.from_settings(tmp_path)


def test_empty_input_is_skipped() -> None:
    masker = AdaptiveMasking(_FakeScorer(), SpanMaskingConfig())  # type: ignore[arg-type]
    result = masker.mask("   ")
    assert result.execution_status == "SKIPPED"
    assert result.skip_reason == "empty_input"
    assert not result.executed


def test_high_entropy_is_skipped() -> None:
    masker = AdaptiveMasking(_FakeScorer(entropy=0.95), SpanMaskingConfig(max_entropy=0.85))  # type: ignore[arg-type]
    result = masker.mask("I want to check something about my account")
    assert result.execution_status == "SKIPPED"
    assert result.skip_reason == "high_entropy"
    assert result.masked_text == "I want to check something about my account"


def test_scoring_failure_returns_failed_status() -> None:
    text = "Please cancel my order [ORDER_ID_1]"
    masker = AdaptiveMasking(_FakeScorer(should_fail=True), SpanMaskingConfig())  # type: ignore[arg-type]
    result = masker.mask(text)
    assert result.execution_status == "FAILED"
    assert result.skip_reason is None
    assert result.failure_reason is not None
    assert result.failure_reason.startswith("FASTTEXT_INFERENCE_ERROR:")
    assert "RuntimeError" in result.failure_reason
    assert result.masked_text == text
    assert not result.executed


def test_scoring_timeout_returns_failed_status_with_original_text() -> None:
    text = "Please cancel my order [ORDER_ID_1]"
    masker = AdaptiveMasking(
        _FakeScorer(should_timeout=True),  # type: ignore[arg-type]
        SpanMaskingConfig(),
        timeout_ms=50,
    )
    result = masker.mask(text)
    assert result.execution_status == "FAILED"
    assert result.skip_reason is None
    assert result.failure_reason is not None
    assert result.failure_reason.startswith("FASTTEXT_TIMEOUT:")
    assert result.masked_text == text
    assert not result.executed


def test_empty_masked_output_falls_back_to_original_text() -> None:
    text = "hello world"
    masker = AdaptiveMasking(
        _FakeScorer(),  # type: ignore[arg-type]
        SpanMaskingConfig(mask_replacement="delete", r_min=1.0, r_max=1.0, min_eligible_tokens=1),
    )
    result = masker.mask(text)
    assert result.execution_status == "FAILED"
    assert result.skip_reason is None
    assert result.failure_reason is not None
    assert result.failure_reason.startswith("MASKING_ERROR:")
    assert result.masked_text == text
    assert not result.executed


def test_protects_negations_placeholders_and_order_refs() -> None:
    text = "I do not want to cancel my order [ORDER_ID_1] please help me now"
    tokens = text.split()
    imps = [0.01] * len(tokens)
    res = adaptive_span_mask(tokens, imps, 0.5, SpanMaskingConfig(r_min=0.2, r_max=0.4))
    assert res.skip_reason is None
    assert "not" in res.masked_text
    assert "cancel" in res.masked_text
    assert "[ORDER_ID_1]" in res.masked_text
    assert "[MASK]" in res.masked_text
    not_idx = tokens.index("not")
    assert res.protected_tokens[not_idx] is True
    assert res.protection_reasons[not_idx] == "negation"


def test_tier_ranking_prefers_neutral_over_mild_positive() -> None:
    tokens = ["hello", "there", "friend", "kindly", "assist", "today"]
    # "hello", "there" are neutral (|I| <= 0.05); "friend", "kindly" are mild positive (0.15)
    imps = [0.01, 0.02, 0.15, 0.15, 0.01, 0.01]
    res = adaptive_span_mask(
        tokens,
        imps,
        0.5,
        SpanMaskingConfig(r_min=0.2, r_max=0.2, max_span_length=2),
    )
    assert res.skip_reason is None
    # Neutral span ("assist today" or "hello there") should be masked, not mild positive
    assert "friend" in res.masked_text
    assert "kindly" in res.masked_text
