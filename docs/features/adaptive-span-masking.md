# Runtime adaptive span masking

> **Status:** Active · **Owner:** ai-service · **Last reviewed:** 2026-11-30

This guide explains how SupportIQ applies FastText-guided adaptive span masking before DistilBERT intent classification, how `fit3-v19` placeholder normalization and temperature scaling work at inference time, and how to test, configure, and debug the feature. It targets developers maintaining or extending `ai-service`.

## Overview

Adaptive span masking reduces DistilBERT's reliance on spurious surface tokens by masking low-importance spans in incoming customer messages while preserving action verbs, negations, order references, and personal-data placeholders.

- **Problem solved:** Intent classifiers can overfit to incidental phrasing. Masking low-importance tokens before classification improves robustness while keeping a full audit record of what was masked.
- **Previous behavior:** `DistilBertClassifier.classify` received raw pseudonymized text directly without placeholder normalization, temperature calibration, or adaptive masking.
- **New behavior:**
  1. When `MASKING_ARTIFACTS_DIR` is configured, `AdaptiveMasking.mask()` scores token importance with an auxiliary FastText model and masks eligible low-importance spans.
  2. `DistilBertClassifier.classify()` normalizes numbered placeholders (`[ORDER_ID_1]` → `[ORDER_ID]`) via `normalize_placeholders()` and applies temperature scaling from `ModelArtifact.temperature`.
- **Out of scope:** Model training (`pipeline/training/`), dynamic padding, or changing DistilBERT tokenization/weights. DistilBERT continues to use `padding="max_length"` and `truncation=True`.

## Architecture

Adaptive masking lives inside the `intent` feature of `ai-service` and is invoked by `ReleasePipeline._analyzed()` before classification.

```mermaid
flowchart LR
    RP["ReleasePipeline._analyzed"] -->|"asyncio.to_thread"| AM["AdaptiveMasking.mask"]
    AM -->|"score(text, deadline)"| FT["FastTextScorer (fasttext.bin)"]
    FT -->|"ScoredMessage (entropies, LOO importances)"| SM["adaptive_span_mask"]
    SM -->|"MaskResult"| AM
    AM -->|"EXECUTED: masked_text / FAILED or SKIPPED: original text"| RP
    RP -->|"message_for_model"| DB["DistilBertClassifier.classify"]
    RP -->|"request.message (always unmasked)"| AUTH["requires_authority"]
```

| Component | Responsibility | Source |
|---|---|---|
| Domain types & port | `AdaptiveMaskingResult` dataclass and `AdaptiveMasker` protocol | [`masking.py`](../../ai-service/app/intent/domain/masking.py) |
| Placeholder normalization | `normalize_placeholders()` and `CORE_ACTION_VERBS` | [`preprocessing.py`](../../ai-service/app/intent/domain/preprocessing.py) |
| FastText scorer | Loads `fasttext.bin`, computes predictive/normalized entropy and LOO token importances in batches of 32 | [`fasttext_scorer.py`](../../ai-service/app/intent/adapters/fasttext_scorer.py) |
| Span masker | Protected-token rules, tier ranking, budget calculation, and `[MASK]` span replacement (`adaptive-span-masking-v1`) | [`span_masking.py`](../../ai-service/app/intent/adapters/span_masking.py) |
| Runtime adapter | Enforces cooperative timeout, empty-output guard, and fail-closed fallback | [`adaptive_masking.py`](../../ai-service/app/intent/adapters/adaptive_masking.py) |
| DistilBERT classifier | Normalizes placeholders and divides logits by `artifact.temperature` (default `1.0`) | [`distilbert_model.py`](../../ai-service/app/intent/adapters/distilbert_model.py) |

## AI/ML runtime characteristics

| Aspect | FastText auxiliary scorer (`FastTextScorer`) | Primary classifier (`DistilBertClassifier`) |
|---|---|---|
| Role | Computes message entropy and leave-one-out (LOO) token importance | Predicts calibrated probabilities across 46 intents |
| Inputs | Pseudonymized text; normalized via `normalize_placeholders()` | `masked_text` if masking `EXECUTED`, else original `request.message`; normalized via `normalize_placeholders()` |
| Outputs | `ScoredMessage` (tokens, predictive/normalized entropy, per-token LOO log-prob delta, 16-char SHA-256 model version) | `IntentDistribution` with temperature scaling |
| Execution | Synchronous C++ `fasttext.predict()` called via `asyncio.to_thread()` | Synchronous PyTorch forward pass called via `asyncio.to_thread()` |
| Resource bound | CPU-bound (holds GIL during C++ `predict` batches) | CPU-bound (`MODEL_CPU_THREADS`, default `2`) |
| Loading | Loaded once at startup in `AdaptiveMasking.from_settings()` when `MASKING_ARTIFACTS_DIR` is set | Loaded once at startup from the release manifest |
| Determinism | Deterministic given `fasttext.bin` and `SpanMaskingConfig` | Deterministic in eval mode |

## Execution flow

1. **Startup wiring:** `release_assets.py` calls `AdaptiveMasking.from_settings(settings.masking_artifacts_dir, timeout_ms=settings.masking_timeout_ms)`. If `masking_artifacts_dir` is `None`, masking is disabled (`enabled == False`). If set, `fasttext.bin` must exist or `FileNotFoundError` is raised at startup.
2. **Pre-checks in `AdaptiveMasking.mask(text)`:**
   - If not `enabled`, returns `execution_status="NOT_CONFIGURED"`, `skip_reason="not_configured"`, and `masked_text=text`.
   - If `not text.strip()`, returns `execution_status="SKIPPED"`, `skip_reason="empty_input"`, and `masked_text=text`.
3. **FastText LOO scoring (`FastTextScorer.score`):**
   - Normalizes placeholders (`normalize_placeholders(text)`), splits on whitespace into `tokens`, and sets `deadline = started + timeout_ms / 1000.0`.
   - Checks `_check_deadline(deadline)`, runs `_predict_proba([cleaned])`, and computes `predictive_entropy` and `normalized_entropy` (`[0.0, 1.0]`).
   - Resolves `resolved_label` to FastText's top predicted label, then generates `n` leave-one-out texts and scores them in batches of `_LOO_BATCH_SIZE = 32`, checking `_check_deadline(deadline)` before every batch and after the loop.
4. **Span masking (`adaptive_span_mask`):**
   - Marks protected tokens: placeholders (`_PROTECTED_PLACEHOLDERS`), negations (`_NEGATIONS`), action words (`CORE_ACTION_VERBS` plus `"delete"`, `"escalate"`), and two-word order references (`_ORDER_WORDS`, e.g., `"my order"`).
   - Skips with `skip_reason="high_entropy"` if `normalized_entropy > config.max_entropy` (`0.85`).
   - Computes `target_rate = r_min + (r_max - r_min) * normalized_entropy` (`0.10` to `0.30`) and `budget = max(1, round(target_rate * n))`.
   - Assigns eligible tokens into tiers (tier 0: `|importance| <= epsilon`; tier 1: `epsilon < importance <= tau_pos`; tier 2: `-tau_neg <= importance < -epsilon`) and builds contiguous spans up to `max_span_length = 3`.
   - Selects lowest-importance spans within `budget` and replaces each selected span with `[MASK]`.
5. **Empty-output guard & downstream handoff:**
   - If `text.strip()` is non-empty but `mask_result.masked_text.strip()` is empty, `_finalize_masked_result` fails closed with `execution_status="FAILED"` and `failure_reason="MASKING_ERROR: ..."` and returns `masked_text=text`.
   - In `ReleasePipeline._analyzed()`, `DistilBertClassifier.classify()` receives `masking.masked_text` **only** when `masking.execution_status == "EXECUTED"`; otherwise it receives `request.message`.
   - `requires_authority()` and `SemanticRetriever.search()` **always** receive the unmasked `request.message` so masking cannot suppress FR-06 / ESC-03 sensitive-term detection.

## Data structures and contracts

- **Internal result:** `AdaptiveMaskingResult` ([`masking.py`](../../ai-service/app/intent/domain/masking.py)) carries `execution_status` (`"EXECUTED"`, `"SKIPPED"`, `"FAILED"`, `"NOT_CONFIGURED"`), `failure_reason`, `skip_reason`, token arrays, entropies, rates, and `duration_ms`.
- **Contract serialization:** `to_adaptive_masking_contract()` in [`trace_builder.py`](../../ai-service/app/suggestions/application/trace_builder.py) maps `AdaptiveMaskingResult` to the public `AdaptiveMaskingExecution` OpenAPI schema ([`AdaptiveMaskingExecution.yaml`](../../contracts/schemas/AdaptiveMaskingExecution.yaml)).
- **Controlled failure reasons:**
  - `FASTTEXT_TIMEOUT`: `TimeoutError` raised by `_check_deadline`.
  - `FASTTEXT_INFERENCE_ERROR`: Any other exception raised by `FastTextScorer.score`.
  - `MASKING_ERROR`: Exception in `adaptive_span_mask` or empty masked output for non-empty input.

## Configuration

| Variable | Purpose | Default | Valid range | Required? |
|---|---|---|---|---|
| `MASKING_ARTIFACTS_DIR` | Directory containing `fasttext.bin`; unset disables adaptive masking | `None` | Valid directory path with `fasttext.bin`, or unset | No |
| `MASKING_TIMEOUT_MS` | Cooperative wall-clock budget for FastText scoring per request | `50` | `1` to `5000` (ms) | No |

Default `SpanMaskingConfig` values in [`span_masking.py`](../../ai-service/app/intent/adapters/span_masking.py): `mask_mode="adaptive"`, `mask_replacement="mask_token"`, `r_min=0.10`, `r_max=0.30`, `max_span_length=3`, `max_entropy=0.85`, `min_eligible_tokens=2`, `epsilon=0.05`, `tau_pos=0.20`, `tau_neg=0.20`.

In `ai-service/Dockerfile`, `fasttext-wheel==0.9.2` is compiled from source on Python 3.14 using `g++` and `CXXFLAGS="-include cstdint"`.

## Failure handling and edge cases

```mermaid
flowchart TD
    Start["AdaptiveMasking.mask(text)"] --> En{"enabled?"}
    En -->|"No"| NC["NOT_CONFIGURED (original text)"]
    En -->|"Yes"| Emp{"text.strip()?"}
    Emp -->|"Empty"| SK1["SKIPPED: empty_input (original text)"]
    Emp -->|"Non-empty"| Scorer["FastTextScorer.score(deadline)"]
    Scorer -->|"TimeoutError"| F1["FAILED: FASTTEXT_TIMEOUT (original text)"]
    Scorer -->|"Other Exception"| F2["FAILED: FASTTEXT_INFERENCE_ERROR (original text)"]
    Scorer -->|"ScoredMessage"| Mask["adaptive_span_mask()"]
    Mask -->|"Exception or empty output"| F3["FAILED: MASKING_ERROR (original text)"]
    Mask -->|"skip_reason set"| SK2["SKIPPED (original text)"]
    Mask -->|"Success"| EX["EXECUTED (masked_text)"]
```

- **Guarantee:** Partially masked text never reaches DistilBERT on failure; every `FAILED` or `SKIPPED` outcome returns `masked_text=text` and `executed=False`, and the pipeline continues to DistilBERT with `request.message`.
- **Known limitation (cooperative timeout):** `_check_deadline()` is cooperative and runs between 32-token LOO batches. It cannot preempt an individual synchronous C++ `fasttext.predict()` call already in progress.

## Testing and verification

Run the adaptive masking, preprocessing, calibration, and pipeline fallback tests from `ai-service/`:

```bash
cd ai-service
uv run pytest tests/unit/intent/test_adaptive_masking.py tests/unit/intent/test_preprocessing.py tests/unit/intent/test_calibration_math.py tests/unit/suggestions/test_release_pipeline.py -v
```

- **Unit tests** use fake `FastTextScorer` and `AdaptiveMasker` doubles to deterministically verify `FASTTEXT_TIMEOUT`, `FASTTEXT_INFERENCE_ERROR`, `MASKING_ERROR`, empty-output fallback, protected-token rules, and `requires_authority` preservation on unmasked input.
- **Local real-model check:** Passing `MASKING_ARTIFACTS_DIR=../artifacts/models/fasttext/06-11-2026-00` loads the 383 MB `fasttext.bin` artifact (measured `c=1` p50 3.99ms, `c=10` p99 46.55ms, 0 failures across 40 requests per concurrency level).

## Extension and maintenance

- **Changing protected words or span rules:** Update [`span_masking.py`](../../ai-service/app/intent/adapters/span_masking.py) and increment `ALGORITHM_VERSION` so persisted `adaptive_masking_executions` rows remain distinguishable.
- **Swapping the masker:** Implement the `AdaptiveMasker` protocol ([`masking.py`](../../ai-service/app/intent/domain/masking.py)) and wire it in [`release_assets.py`](../../ai-service/app/composition_root/release_assets.py).
- **Constraint to preserve:** `ai-service` must never import `pipeline/` (enforced by `import-linter`), and `requires_authority()` must always receive `request.message`, never `masked_text`.
