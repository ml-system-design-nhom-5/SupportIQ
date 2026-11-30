"""The runtime adaptive-masking adapter: FastText scoring + span masking before DistilBERT.

Loads the pre-trained FastText model at startup, scores each incoming message
(entropy + token importance), applies adaptive span masking, and returns the masked
text plus a per-request execution record. The masked text is what DistilBERT
classifies; the original is preserved for traceability.

Nothing here writes training data or accepts an arbitrary client path.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from app.intent.adapters.fasttext_scorer import FastTextScorer, ScoredMessage
from app.intent.adapters.span_masking import (
    ALGORITHM_VERSION,
    MaskResult,
    SpanMaskingConfig,
    adaptive_span_mask,
)
from app.intent.domain import AdaptiveMaskingResult

_ExecutionStatus = Literal["EXECUTED", "SKIPPED", "FAILED", "NOT_CONFIGURED"]

FAILURE_FASTTEXT_TIMEOUT = "FASTTEXT_TIMEOUT"
FAILURE_FASTTEXT_INFERENCE_ERROR = "FASTTEXT_INFERENCE_ERROR"
FAILURE_MASKING_ERROR = "MASKING_ERROR"


@dataclass(frozen=True, slots=True)
class _EarlyOutcome:
    fasttext_version: str
    skip_reason: str | None
    failure_reason: str | None
    execution_status: _ExecutionStatus
    duration_ms: int


class AdaptiveMasking:
    """Apply adaptive span masking to one request before intent classification."""

    def __init__(
        self,
        scorer: FastTextScorer | None,
        config: SpanMaskingConfig | None,
        timeout_ms: int | None = None,
    ) -> None:
        """Keep the scorer, the masking config, and the optional timeout.

        Args:
            scorer: The loaded FastText scorer, or None when masking is not configured.
            config: The masking configuration, or None when masking is disabled.
            timeout_ms: Optional maximum masking budget in milliseconds.
        """
        self._scorer = scorer
        self._config = config
        self._timeout_ms = timeout_ms

    @classmethod
    def from_settings(
        cls,
        masking_artifacts_dir: Path | None,
        config: SpanMaskingConfig | None = None,
        timeout_ms: int | None = None,
    ) -> "AdaptiveMasking":
        """Build from ai-service settings.

        Args:
            masking_artifacts_dir: The configured root of FastText artifacts, or None.
            config: The masking configuration; defaults to adaptive mode when omitted.
            timeout_ms: Optional maximum masking budget in milliseconds.

        Returns:
            An adapter that is disabled when the directory or model file is missing.
        """
        if masking_artifacts_dir is None:
            return cls(scorer=None, config=None, timeout_ms=timeout_ms)
        model_path = masking_artifacts_dir / "fasttext.bin"
        if not masking_artifacts_dir.is_dir() or not model_path.is_file():
            msg = f"FastText adaptive masking model not found at {model_path}"
            raise FileNotFoundError(msg)
        scorer = FastTextScorer(model_path)
        return cls(
            scorer=scorer,
            config=config or SpanMaskingConfig(),
            timeout_ms=timeout_ms,
        )

    @property
    def enabled(self) -> bool:
        """True when the FastText model is loaded and masking is configured."""
        return self._scorer is not None and self._config is not None

    def _early_result(
        self,
        exec_id: str,
        cfg_version: str,
        text: str,
        outcome: _EarlyOutcome,
    ) -> AdaptiveMaskingResult:
        tokens = text.split() if outcome.execution_status == "FAILED" else []
        return AdaptiveMaskingResult(
            masking_execution_id=exec_id,
            executed=False,
            fasttext_model_version=outcome.fasttext_version,
            algorithm_version=ALGORITHM_VERSION,
            configuration_version=cfg_version,
            original_text=text,
            masked_text=text,
            predictive_entropy=None,
            normalized_entropy=None,
            target_rate=None,
            actual_rate=None,
            masking_budget_tokens=None,
            tokens=tokens,
            masked_token_indices=[],
            protected_tokens=[False] * len(tokens),
            protection_reasons=[None] * len(tokens),
            token_importances=[0.0] * len(tokens),
            skip_reason=outcome.skip_reason,
            failure_reason=outcome.failure_reason,
            execution_status=outcome.execution_status,
            duration_ms=outcome.duration_ms,
        )

    def _finalize_masked_result(
        self,
        exec_id: str,
        cfg_version: str,
        text: str,
        outcome: tuple[ScoredMessage, MaskResult, int],
    ) -> AdaptiveMaskingResult:
        scored, mask_result, duration_ms = outcome
        if text.strip() and not mask_result.masked_text.strip():
            return AdaptiveMaskingResult(
                masking_execution_id=exec_id,
                executed=False,
                fasttext_model_version=scored.fasttext_model_version,
                algorithm_version=ALGORITHM_VERSION,
                configuration_version=cfg_version,
                original_text=text,
                masked_text=text,
                predictive_entropy=scored.predictive_entropy,
                normalized_entropy=scored.normalized_entropy,
                target_rate=mask_result.target_rate,
                actual_rate=0.0,
                masking_budget_tokens=mask_result.masking_budget_tokens,
                tokens=list(scored.tokens),
                masked_token_indices=[],
                protected_tokens=mask_result.protected_tokens,
                protection_reasons=mask_result.protection_reasons,
                token_importances=list(scored.token_importances),
                skip_reason=None,
                failure_reason=(
                    f"{FAILURE_MASKING_ERROR}: Masking produced empty output for non-empty input"
                ),
                execution_status="FAILED",
                duration_ms=duration_ms,
            )
        executed = mask_result.skip_reason is None
        return AdaptiveMaskingResult(
            masking_execution_id=exec_id,
            executed=executed,
            fasttext_model_version=scored.fasttext_model_version,
            algorithm_version=ALGORITHM_VERSION,
            configuration_version=cfg_version,
            original_text=text,
            masked_text=mask_result.masked_text,
            predictive_entropy=scored.predictive_entropy,
            normalized_entropy=scored.normalized_entropy,
            target_rate=mask_result.target_rate,
            actual_rate=mask_result.actual_rate,
            masking_budget_tokens=mask_result.masking_budget_tokens,
            tokens=list(scored.tokens),
            masked_token_indices=mask_result.masked_token_indices,
            protected_tokens=mask_result.protected_tokens,
            protection_reasons=mask_result.protection_reasons,
            token_importances=list(scored.token_importances),
            skip_reason=mask_result.skip_reason,
            failure_reason=None,
            execution_status="EXECUTED" if executed else "SKIPPED",
            duration_ms=duration_ms,
        )

    def _failed_outcome(
        self,
        started: float,
        failure_reason: str,
    ) -> _EarlyOutcome:
        return _EarlyOutcome(
            fasttext_version=self._scorer.model_version if self._scorer is not None else "",
            skip_reason=None,
            failure_reason=failure_reason,
            execution_status="FAILED",
            duration_ms=round((time.monotonic() - started) * 1000),
        )

    def _run_masking(
        self,
        exec_id: str,
        cfg_version: str,
        text: str,
        runtime: tuple[FastTextScorer, SpanMaskingConfig, float],
    ) -> AdaptiveMaskingResult:
        scorer, config, started = runtime
        deadline = started + (self._timeout_ms / 1000.0) if self._timeout_ms is not None else None
        try:
            scored, _resolved_label = scorer.score(text, deadline=deadline)
        except TimeoutError as exc:
            return self._early_result(
                exec_id,
                cfg_version,
                text,
                self._failed_outcome(started, f"{FAILURE_FASTTEXT_TIMEOUT}: {exc}"),
            )
        except Exception as exc:
            return self._early_result(
                exec_id,
                cfg_version,
                text,
                self._failed_outcome(
                    started, f"{FAILURE_FASTTEXT_INFERENCE_ERROR}: {type(exc).__name__}: {exc}"
                ),
            )
        try:
            mask_result = adaptive_span_mask(
                list(scored.tokens),
                list(scored.token_importances),
                scored.normalized_entropy,
                config,
            )
        except Exception as exc:
            return self._early_result(
                exec_id,
                cfg_version,
                text,
                self._failed_outcome(
                    started, f"{FAILURE_MASKING_ERROR}: {type(exc).__name__}: {exc}"
                ),
            )
        duration_ms = round((time.monotonic() - started) * 1000)
        return self._finalize_masked_result(
            exec_id,
            cfg_version,
            text,
            (scored, mask_result, duration_ms),
        )

    def mask(self, text: str) -> AdaptiveMaskingResult:
        """Mask one request: score with FastText, apply span masking, return the result.

        Args:
            text: The pseudonymized customer message. Confidential.

        Returns:
            The execution record with the masked text that DistilBERT should receive.
        """
        started = time.monotonic()
        exec_id = uuid.uuid4().hex
        cfg_version = self._config.config_version() if self._config is not None else ""

        if not self.enabled or self._scorer is None or self._config is None:
            return self._early_result(
                exec_id,
                cfg_version,
                text,
                _EarlyOutcome(
                    fasttext_version="",
                    skip_reason="not_configured",
                    failure_reason=None,
                    execution_status="NOT_CONFIGURED",
                    duration_ms=round((time.monotonic() - started) * 1000),
                ),
            )

        if not text.strip():
            return self._early_result(
                exec_id,
                cfg_version,
                text,
                _EarlyOutcome(
                    fasttext_version=self._scorer.model_version,
                    skip_reason="empty_input",
                    failure_reason=None,
                    execution_status="SKIPPED",
                    duration_ms=round((time.monotonic() - started) * 1000),
                ),
            )

        return self._run_masking(exec_id, cfg_version, text, (self._scorer, self._config, started))
