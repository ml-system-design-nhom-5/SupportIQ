# SupportIQ `ai-service` Optimization & Simplification

- **Author:** FatPandaC8
- **Status:** Draft
- **Date:** 2026-11-30

--------------------------------------------------------------------------------

## Overview

`ai-service` is the stateless FastAPI service that runs SupportIQ's customer-ticket analysis and drafting pipeline: FastText Adaptive Masking, DistilBERT (`fit3-v19`) intent classification, BGE semantic KB retrieval, deterministic routing/grounding, and Gemini drafting/judging. This design addresses three verified issues without changing production model weights, API contracts, database schemas, or architectural boundaries:

1. **Masking failure/timeout resilience:** Replace the current fail-closed `IntentModelError` on masking failure with an original-normalized-input fallback and add a bounded masking timeout guard.
2. **Concurrent throughput on 2 vCPUs:** Eliminate PyTorch intra-op thread thrashing (`MODEL_CPU_THREADS=1` with sequential execution) and reduce DistilBERT inference cost via parity-gated dynamic padding (`padding=True`), batched FastText LOO scoring, and single-pass span protection.
3. **Pipeline maintainability:** Extract ~350–400 lines of untyped trace/evaluation builders from `ReleasePipeline` (`release_pipeline.py`, 1,820 lines) into a dedicated module and replace private attribute inspection (`getattr(ctx.judge, "_options", None)`) with a typed `DraftJudge.model_name` property.

## The Problem

Code inspection and 2-core pinned concurrency benchmarks (`taskset -c 0,1`, `torch==2.15.0+cpu`, `release-fit3-v19`) identified four concrete problems:

1. **Masking failures abort requests instead of falling back:** `ReleasePipeline._analyzed()` raises `IntentModelError` whenever `masking.execution_status == "FAILED"`, turning any FastText or masking error into an HTTP failure instead of classifying the original normalized message. Additionally, `AdaptiveMasking.mask()` has no timeout guard.
2. **Thread oversubscription collapses concurrent throughput:** With `CPU_CORES=2.0` and `MAX_CONCURRENT_INPUTS=10` in `modal_app.py`, the default `MODEL_CPU_THREADS=2` causes concurrent requests to spawn competing PyTorch intra-op thread pools. At concurrency 10, throughput drops from `17.47 req/s` (`conc=1`) to `9.40 req/s` (`p99=1381.34 ms`). Parallelizing BGE retrieval and DistilBERT via `asyncio.gather()` worsens contention (`6.57 req/s` at `conc=10` with 2 threads; `17.05 req/s` vs `17.96 req/s` sequential with 1 thread).
3. **Wasted CPU compute in tokenization and masking:** `DistilBertClassifier.classify()` pads every input to `max_length=64` (`37.97–40.55 ms` vs `19.84 ms` with `padding=True`), `ReleasePipeline._analyzed()` runs a discarded `normalize_placeholders()` call, `FastTextScorer.score()` executes `N` sequential `predict()` calls instead of one batched call, and `span_masking.py` scans `_protected_token_mask()` twice per request.
4. **Monolithic orchestration and private attribute coupling:** `ReleasePipeline` spans 1,820 lines, mixing async orchestration with untyped `dict[str, object]` trace/evaluation assembly and `getattr(ctx.judge, "_options", None)` reflection.

## Goals

- **Zero request aborts on masking failure or timeout:** Always fall back to the original normalized message when Adaptive Masking fails or exceeds `masking_timeout_ms`, recording `execution_status="FAILED"` and controlled `failure_reason` values (`FASTTEXT_TIMEOUT`, `FASTTEXT_INFERENCE_ERROR`, `MASKING_ERROR`) without changing `AdaptiveMaskingExecution.yaml` or database `CHECK` constraints.
- **Higher sustainable concurrent throughput on `CPU_CORES=2.0`:** Achieve at least `17.5+ req/s` at `conc=10` (up from `9.40 req/s`) and cut `p99` latency by ~50% via `MODEL_CPU_THREADS=1` and sequential execution, with further gains upon adopting DistilBERT `padding=True`.
- **Full `fit3-v19` parity before enabling dynamic padding:** Verify `padding=True` against `padding="max_length"` on the frozen evaluation set across logits, label agreement, accuracy, macro F1, per-class F1, confidence, and boundary lengths (short, typical, near-64-token, single, and batched) before adoption.
- **Leaner pipeline orchestration within existing guardrails:** Reduce `release_pipeline.py` by ~350–400 lines and eliminate private attribute access while keeping all 9 `import-linter` contracts, `pyright` (0 errors), `ruff` complexity limits, and all 993+ tests passing.

## Non-Goals

- Retraining `fit3-v19` or FastText, modifying model weights, or changing production release pins.
- Adding a `TIMED_OUT` enum to `AdaptiveMaskingExecution.yaml` or migrating `backend` table `adaptive_masking_executions` (`r0004`).
- Parallelizing `SemanticRetriever.search` and `DistilBertClassifier.classify` with `asyncio.gather()` (empirically shown to degrade 2-core throughput and tail latency).
- Weakening `import-linter` contracts or `ruff` lint/complexity rules.

## Open Questions

- **DistilBERT `padding=True` frozen-eval parity:** Does `padding=True` satisfy exact predicted-label agreement and metric parity on the frozen evaluation set across short, typical, and near-64-token inputs? (If any discrepancy appears, `padding="max_length"` remains unchanged.)

## Critical User Journeys (CUJs)

### CUJ 1: Masking Timeout or Error Fallback During Ticket Analysis

- **Given:** `ai-service` is running with Adaptive Masking enabled (`MASKING_ARTIFACTS_DIR` set), and a customer submits a ticket whose FastText scoring raises an exception or exceeds `masking_timeout_ms`.
- **When:** `POST /v1/analyses` or `POST /v1/drafts` invokes `ReleasePipeline._analyzed()`.
- **Then:** `AdaptiveMasking.mask()` catches the error or timeout, returns `execution_status="FAILED"` with `failure_reason` set to `FASTTEXT_TIMEOUT`, `FASTTEXT_INFERENCE_ERROR`, or `MASKING_ERROR` and `masked_text` equal to the original message; `ReleasePipeline._analyzed()` does not raise `IntentModelError` and passes the original normalized message to `DistilBertClassifier.classify()`, recording `masked_input_used=False` in `pipeline_trace`.

### CUJ 2: High-Concurrency Ticket Burst on 2-vCPU Modal Replica

- **Given:** A Modal replica configured with `CPU_CORES=2.0`, `MAX_CONCURRENT_INPUTS=10`, and `MODEL_CPU_THREADS=1` receives 10 simultaneous `POST /v1/analyses` or `POST /v1/drafts` requests.
- **When:** `ReleasePipeline._analyzed()` executes Adaptive Masking, DistilBERT classification, and BGE retrieval sequentially per request across worker threads.
- **Then:** The replica sustains ~18+ req/s without thread-pool thrashing, completes all requests with zero errors, and keeps `p99` analysis latency under ~700 ms (or lower with `padding=True`).

--------------------------------------------------------------------------------

## Technical Plan (Architecture)

### 1. Request Execution & Fallback Flow

```text
POST /v1/analyses | /v1/drafts
  │
  ▼
ReleasePipeline._analyzed() [sequential in asyncio.to_thread, MODEL_CPU_THREADS=1]
  ├──► AdaptiveMasking.mask(msg, timeout_ms)
  │       ├── OK      ──► masked_text (execution_status="EXECUTED" | "SKIPPED")
  │       └── Error / Timeout
  │             ──► masked_text = msg (execution_status="FAILED",
  │                 failure_reason in {FASTTEXT_TIMEOUT, FASTTEXT_INFERENCE_ERROR, MASKING_ERROR})
  │             ──► NO IntentModelError raised; DistilBERT receives original normalized msg
  ├──► DistilBertClassifier.classify(message_for_model) [padding=True after parity gate]
  ├──► SemanticRetriever.search(request.message)
  └──► assess_intent -> assess_evidence -> requires_authority -> route
```

### 2. Component Design

#### A. Masking Timeout & Fallback (`intent` + `suggestions`)

- **`Settings.masking_timeout_ms`** (`app/platform/settings.py`): Add a typed positive integer setting (e.g. default `50 ms`, bounded `1..5000`) passed through `composition_root/release_assets.py` into `AdaptiveMasking.from_settings()`.
- **`FastTextScorer.score()`** (`app/intent/adapters/fasttext_scorer.py`):
  1. Replace the `N`-iteration Python loop of `self._predict_proba([masked_text])` with a single batched `self._predict_proba(loo_texts)` call.
  2. Accept an optional `deadline: float | None` (`time.monotonic() + timeout_s`). Check the deadline before the full-message `predict()` and before the batched LOO `predict()` call; raise `TimeoutError` if exceeded so no partial importance scores are produced.
- **`AdaptiveMasking.mask()`** (`app/intent/adapters/adaptive_masking.py`):
  1. Wrap `self._scorer.score(text, deadline=...)` and `adaptive_span_mask(...)` in explicit exception/timeout handling:
     - `TimeoutError` -> `execution_status="FAILED"`, `failure_reason="FASTTEXT_TIMEOUT"`
     - `FastTextScorer` exception -> `execution_status="FAILED"`, `failure_reason="FASTTEXT_INFERENCE_ERROR"`
     - `adaptive_span_mask` / post-check invalid output -> `execution_status="FAILED"`, `failure_reason="MASKING_ERROR"`
  2. On any `FAILED` outcome, set `masked_text=text` (original input) and `skip_reason=None`, ensuring `transformed_input == original_input` and no partial transformation ever reaches DistilBERT.
- **`ReleasePipeline._analyzed()`** (`app/suggestions/application/release_pipeline.py`):
  1. Remove `if masking.execution_status == "FAILED": raise IntentModelError`.
  2. Use `message_for_model = masking.masked_text if masking.execution_status == "EXECUTED" else request.message`.
  3. Record `masked_input_used = masking is not None and masking.executed` in `pipeline_trace`, and remove the dead `_normalized = normalize_placeholders(request.message)` call (retaining the `text_normalization` stage entry in `PipelineTrace` with `duration_ms=0` for UI compatibility).

#### B. Single-Pass Span Protection & Budget (`intent/adapters/span_masking.py`)

- Compute `_protected_token_mask(tokens)` once inside `adaptive_span_mask()` and reuse it for both `_eligible_and_rate()` and the returned `MaskResult`.
- Compute `masking_budget_tokens` once in `adaptive_span_mask()` and expose it on `MaskResult` so `AdaptiveMasking._finalize_masked_result()` reads it directly instead of recomputing it.

#### C. Throughput-First Threading & Dynamic Padding (`composition_root` + `intent`)

- **Sequential execution + `MODEL_CPU_THREADS=1`:** Keep `_analyzed()` sequential (`AdaptiveMasking` -> `DistilBertClassifier` -> `SemanticRetriever`) and set `MODEL_CPU_THREADS=1` in Modal/production configuration (`Settings` default or Modal env in `modal_app.py`), preventing intra-op thread oversubscription across `MAX_CONCURRENT_INPUTS=10` on `CPU_CORES=2.0`.
- **DistilBERT `padding=True`:** Change `padding="max_length"` to `padding=True` in `DistilBertClassifier.classify()` (`app/intent/adapters/distilbert_model.py`) **only after** passing the frozen-evaluation-set parity gate against `fit3-v19`.

#### D. Pipeline & Trace Extraction (`suggestions` + `drafting`)

- **`DraftJudge.model_name`** (`app/drafting/domain/judge.py`, `app/drafting/adapters/gemini_judge.py`): Add a read-only `model_name: str` property to the `DraftJudge` protocol and `GeminiJudgeClient`, eliminating `getattr(ctx.judge, "_options", None)` in `release_pipeline.py`.
- **`suggestions/application/trace_builder.py`:** Move `_StageTimings`, `_TraceContext`, `_trace_analysis_stages`, `_trace_draft_stages`, `_trace_judge_stages`, `_build_pipeline_trace`, `_build_judge_evaluation`, and `_to_adaptive_masking_contract` out of `release_pipeline.py` into `trace_builder.py` (staying inside `suggestions/application/` so all 9 `import-linter` contracts and Ruff complexity limits remain satisfied).

--------------------------------------------------------------------------------

## Alternatives Considered

### Alternative A: Concurrent BGE Retrieval and DistilBERT Classification via `asyncio.gather()`

- **Pros:** Reduces isolated single-request latency when spare CPU cores are available by overlapping `SemanticRetriever.search()` (`13.74–19.96 ms`) with `AdaptiveMasking` + `DistilBertClassifier`.
- **Cons:** On Modal's 2-vCPU footprint (`CPU_CORES=2.0`), `asyncio.gather()` caused PyTorch/OpenMP thread oversubscription and thread-pool scheduling overhead, reducing throughput at every concurrency level (`6.57` vs. `9.40 req/s` at `conc=10` with `MODEL_CPU_THREADS=2`; `17.05` vs. `17.96 req/s` at `conc=10` with `MODEL_CPU_THREADS=1`) and inflating `p99` latency.
- **Reason for Rejection:** Rejected by author: Empirically benchmarked 2-core throughput and tail latency were worse than sequential execution with `MODEL_CPU_THREADS=1`.

### Alternative B: Adding a `TIMED_OUT` Enum Value to `AdaptiveMaskingExecution.execution_status`

- **Pros:** Distinguishes masking timeouts from masking exceptions at the top-level `execution_status` enum.
- **Cons:** Requires modifying `contracts/schemas/AdaptiveMaskingExecution.yaml`, regenerating contract models across `ai-service`, `backend`, and `frontend`, updating frontend status badge handling, and running an Alembic migration to alter the `CHECK` constraint in `backend/app/migrations/versions/r0004_adaptive_masking.py`.
- **Reason for Rejection:** Rejected by author: Keeping `execution_status="FAILED"` and distinguishing causes via controlled `failure_reason` values (`FASTTEXT_TIMEOUT`, `FASTTEXT_INFERENCE_ERROR`, `MASKING_ERROR`) achieves full observability without contract or database migrations.

### Alternative C: Relaxing `import-linter` Boundaries to Merge `suggestions/application` and `suggestions/api` Mappers

- **Pros:** Would allow `trace_builder` functions to construct `app.generated` Pydantic models directly without intermediate mapping in `suggestions/api/responses.py`.
- **Cons:** Violates `ARCH-11` (`Domain and application code use no framework, model library, or SDK`) and weakens repository-wide architectural enforcement.
- **Reason for Rejection:** Rejected by author: Extracting `trace_builder.py` inside `suggestions/application/` achieves clean separation and shrinks `release_pipeline.py` while keeping all 9 `import-linter` contracts intact.

--------------------------------------------------------------------------------

## Non-Functional Requirements

- **Security & Privacy:** Fallback on masking `FAILED` passes the original pseudonymized message (already pseudonymized by `backend` per FR-09) to `DistilBertClassifier`, never to external LLM providers without second-layer `mask_personal_data()`. No raw customer messages or secrets are logged (`LOG-29`).
- **Performance & Latency:** Under `CPU_CORES=2.0` and `MAX_CONCURRENT_INPUTS=10`, `MODEL_CPU_THREADS=1` with sequential execution targets `~18 req/s` peak analysis throughput and `p99 < 700 ms` (before `padding=True` gains). Masking timeout is bounded by `masking_timeout_ms`.
- **Rollout & Rollback:** `MODEL_CPU_THREADS` is an environment setting, allowing immediate rollback. `DistilBertClassifier` `padding=True` is gated behind frozen-eval-set parity verification and can be reverted in one parameter change without touching `fit3-v19` weights or release manifests.

--------------------------------------------------------------------------------

## Detailed Implementation Plan

### Target Files to Create/Modify

#### 1. `ai-service/app/platform/settings.py` & `ai-service/.env.example` (Modify)

- **Type / Scope:** Configuration / Platform Settings
- **Proposed Changes:** Add `masking_timeout_ms: Annotated[int, Field(ge=1, le=5_000)] = 50` to `Settings`, and document `MASKING_TIMEOUT_MS` in `ai-service/.env.example`. Update `model_cpu_threads` documentation/default notes for 2-vCPU concurrent throughput (`1` recommended on `CPU_CORES=2.0`).
- **Rationale:** Exposes a validated startup timeout bound for runtime Adaptive Masking without hardcoding magic values (`CODE-6`, `ARCH-33`).

#### 2. `ai-service/modal_app.py` (Modify)

- **Type / Scope:** Deployment Configuration
- **Proposed Changes:** Set `MODEL_CPU_THREADS=1` in the container environment configuration of the Modal app (preserving `CPU_CORES=2.0` and `MAX_CONCURRENT_INPUTS=10`).
- **Rationale:** Prevents PyTorch intra-op thread oversubscription under concurrent Modal traffic, raising `conc=10` throughput from `9.40 req/s` to `17.96 req/s` in 2-core pinned benchmarks.

#### 3. `ai-service/app/intent/adapters/fasttext_scorer.py` (Modify)

- **Type / Scope:** Intent Adapter (FastText Scoring)
- **Proposed Changes:**
  - Update `FastTextScorer.score(text, gold_label=None, *, deadline: float | None = None)` to check `time.monotonic() > deadline` before full-text prediction and before LOO prediction, raising `TimeoutError` if exceeded.
  - Replace the `N`-iteration Python loop calling `self._predict_proba([masked_text])` with a single batched `self._predict_proba(loo_texts)` call (handling `n == 1` cleanly).
- **Rationale:** Bounds FastText scoring latency and eliminates redundant Python-to-C++ pybind crossings (~7–13% LOO speedup).

#### 4. `ai-service/app/intent/adapters/span_masking.py` (Modify)

- **Type / Scope:** Intent Adapter (Span Masking)
- **Proposed Changes:**
  - Add `masking_budget_tokens: int` to `MaskResult`.
  - Compute `_protected_token_mask(tokens)` once inside `adaptive_span_mask()` and pass it into `_eligible_and_rate()` and `MaskResult`, eliminating the second scan.
- **Rationale:** Removes duplicate O(N) token/regex scanning and establishes a single source of truth for `masking_budget_tokens`.

#### 5. `ai-service/app/intent/adapters/adaptive_masking.py` (Modify)

- **Type / Scope:** Intent Adapter (Adaptive Masking Orchestrator)
- **Proposed Changes:**
  - Accept `timeout_ms: int | None = None` in `AdaptiveMasking.__init__` and `AdaptiveMasking.from_settings(masking_artifacts_dir, config=None, timeout_ms=None)`.
  - Define controlled `failure_reason` constants: `FASTTEXT_TIMEOUT`, `FASTTEXT_INFERENCE_ERROR`, `MASKING_ERROR`.
  - Compute `deadline = time.monotonic() + (timeout_ms / 1000.0)` when `timeout_ms` is set; catch `TimeoutError` (`FASTTEXT_TIMEOUT`), scorer exceptions (`FASTTEXT_INFERENCE_ERROR`), and span-masking/invalid-output errors (`MASKING_ERROR`), returning `execution_status="FAILED"`, `masked_text=text` (original input), and `skip_reason=None`.
  - Read `mask_result.masking_budget_tokens` directly instead of recomputing it.
- **Rationale:** Guarantees bounded masking latency, controlled failure diagnostics, and safe original-input fallback while preserving `AdaptiveMaskingExecution.yaml`.

#### 6. `ai-service/app/composition_root/release_assets.py` (Modify)

- **Type / Scope:** Composition Root Wiring
- **Proposed Changes:** Pass `settings.masking_timeout_ms` to `AdaptiveMasking.from_settings(...)` inside `_pipeline_ports()`.
- **Rationale:** Wires the validated startup timeout setting into the `AdaptiveMasking` adapter (`ARCH-21`).

#### 7. `ai-service/app/intent/adapters/distilbert_model.py` (Modify — Gated on Parity Verification)

- **Type / Scope:** Intent Adapter (DistilBERT Inference)
- **Proposed Changes:** Change `padding="max_length"` to `padding=True` in `DistilBertClassifier.classify()` **only after** the frozen-evaluation-set parity suite passes all acceptance criteria.
- **Rationale:** Reduces single-message DistilBERT CPU inference latency by ~48% (`37.97 ms` -> `19.84 ms`) without modifying `fit3-v19` weights.

#### 8. `ai-service/app/drafting/domain/judge.py` & `ai-service/app/drafting/adapters/gemini_judge.py` (Modify)

- **Type / Scope:** Drafting Port & Adapter
- **Proposed Changes:** Add `@property def model_name(self) -> str` to the `DraftJudge` protocol and implement it on `GeminiJudgeClient` returning `self._options.model`.
- **Rationale:** Eliminates `getattr(ctx.judge, "_options", None)` private attribute inspection in `suggestions/application`.

#### 9. `ai-service/app/suggestions/application/trace_builder.py` (Create)

- **Type / Scope:** Suggestions Application Layer
- **Proposed Changes:** Extract `StageTimings`, `TraceContext`, `build_pipeline_trace`, `build_judge_evaluation`, `to_adaptive_masking_contract`, and stage-trace helpers from `release_pipeline.py` into `trace_builder.py` (importing only from `suggestions/domain`, `intent`, `drafting`, and `platform` public APIs).
- **Rationale:** Reduces `release_pipeline.py` by ~350–400 lines and isolates trace/evaluation formatting from pipeline orchestration while keeping all 9 `import-linter` contracts intact.

#### 10. `ai-service/app/suggestions/application/release_pipeline.py` (Modify)

- **Type / Scope:** Suggestions Application Layer
- **Proposed Changes:**
  - Remove `if masking.execution_status == "FAILED": raise IntentModelError` in `_analyzed()`.
  - Use `message_for_model = masking.masked_text if masking.execution_status == "EXECUTED" else request.message`.
  - Remove dead `_normalized = normalize_placeholders(request.message)` in `_analyzed()` (keeping the `text_normalization` stage entry in `PipelineTrace` with `duration_ms=0`).
  - Replace `getattr(judge, "_options", None)` with `judge.model_name`.
  - Delegate trace/evaluation payload building to `trace_builder.py`.
- **Rationale:** Fixes the fail-closed masking bug, removes dead work, and simplifies `ReleasePipeline` to pure orchestration.

#### 11. `ai-service/tests/unit/` & `ai-service/tests/integration/` (Modify)

- **Type / Scope:** Unit, Integration & Real-Model Tests
- **Proposed Changes:**
  - `tests/unit/intent/test_adaptive_masking.py`: Add timeout tests (`FASTTEXT_TIMEOUT`), scorer error tests (`FASTTEXT_INFERENCE_ERROR`), invalid-output tests (`MASKING_ERROR`), and verify `masked_text == original_input` on all `FAILED` paths.
  - `tests/unit/intent/test_fasttext_scorer.py` (or `test_adaptive_masking.py`): Verify batched LOO equivalence against sequential LOO (`< 1e-12` diff, including `n=0` and `n=1`).
  - `tests/unit/suggestions/test_release_pipeline.py`: Add regression test for `masking.execution_status == "FAILED"` verifying no `IntentModelError`, DistilBERT receives original input, `masked_input_used=False`, and `adaptive_masking` metadata records `FAILED`.
  - `tests/unit/intent/test_distilbert_model.py`: Add `@pytest.mark.real_model` parity test for `padding=True` vs `padding="max_length"` on `fit3-v19`.
  - `tests/unit/drafting/fakes.py` / `test_gemini_judge.py`: Update fake `DraftJudge` implementations with `model_name`.
- **Rationale:** Enforces `TEST-01` and verifies all behavioral invariants and performance optimizations.

#### 12. `ai-service/README.md` (Modify)

- **Type / Scope:** Documentation
- **Proposed Changes:** Document `MASKING_TIMEOUT_MS`, `MODEL_CPU_THREADS=1` throughput guidance, and the `FAILED` fallback behavior on masking error/timeout.
- **Rationale:** Keeps repository documentation synchronized with code and configuration changes (`docs/README.md`).

### Verification Plan

- **Static Analysis & Linting:** `cd ai-service && uv run ruff format --check . && uv run ruff check .`
- **Type Checking:** `cd ai-service && uv run --locked --group deploy pyright` (0 errors, 0 warnings)
- **Layer Boundaries:** `cd ai-service && uv run lint-imports` (9/9 contracts kept)
- **Unit, Integration & Contract Tests:** `cd ai-service && uv run pytest` (all 993+ tests passing)
- **DistilBERT Parity Gate (before enabling `padding=True`):** Run `padding=True` vs `padding="max_length"` on the frozen evaluation set comparing logits, predicted-label agreement, accuracy, macro F1, per-class F1, confidence, short/typical/near-64-token inputs, and single vs batched inference.
- **Concurrency Benchmark:** Re-run 2-core pinned benchmark (`taskset -c 0,1`) at concurrency `1, 2, 5, 10` with `MODEL_CPU_THREADS=1` and sequential execution to confirm sustained throughput (`>= 17.5 req/s` at `conc=10`) and tail-latency targets.

--------------------------------------------------------------------------------

Drafted with EGM.
