# Pipeline trace and developer observability

> **Status:** Active · **Owner:** team · **Last reviewed:** 2026-11-30

This guide explains how SupportIQ captures per-stage execution traces, adaptive masking records, and judge evaluations in `ai-service`, persists them in `backend` (PostgreSQL), and exposes them to `staff` and `manager` users in the `/console` developer details modal.

## Overview

When an AI suggestion is generated, abstained, or fails, developers and support leads need to inspect what happened at each stage without reading raw server logs or exposing customer personal data.

- **Problem solved:** Replaces ad-hoc log inspection with a structured, contract-validated observability record (`PipelineTrace`, `AdaptiveMaskingExecution`, `JudgeEvaluation`) persisted per suggestion.
- **Previous behavior:** `ai-service` returned only analysis, draft/no-draft status, and coarse `step_latencies`; `backend` had no `adaptive_masking_executions` table or developer-details endpoint.
- **New behavior:** `ai-service` builds a unified `PipelineTrace` alongside `adaptive_masking` and `evaluation` payloads; `backend` stores them in PostgreSQL (`r0004_adaptive_masking` + `suggestion_parts`) and serves them at `GET /v1/console/tickets/{ticketId}/suggestions/{suggestionId}/developer-details`; `frontend` renders them in a three-tab modal when Dev mode is enabled.
- **Out of scope:** Customer and `admin` roles never have access to developer details (enforced by `OperationId.GET_CONSOLE_TICKET` authorization).

## Architecture

```mermaid
flowchart LR
    AI["ai-service (trace_builder.py + responses.py)"] -->|"adaptive_masking, pipeline_trace, evaluation"| BE["backend (PostgresSuggestionStore)"]
    BE -->|"INSERT adaptive_masking_executions + suggestion_parts"| DB[("PostgreSQL")]
    FE["frontend (useDeveloperDetails)"] -->|"GET /v1/console/tickets/{id}/suggestions/{sid}/developer-details"| API["backend console API"]
    API -->|"GetSuggestionDeveloperDetails"| BE
    FE -->|"renders 3 tabs"| MODAL["DeveloperDetailsModal"]
```

| Layer | Component | Source |
|---|---|---|
| `ai-service` trace builder | `build_pipeline_trace()`, `build_judge_evaluation()`, `to_adaptive_masking_contract()` | [`trace_builder.py`](../../ai-service/app/suggestions/application/trace_builder.py) |
| `ai-service` API serialization | Serializes `adaptive_masking`, `pipeline_trace`, `evaluation` on draft/analysis responses | [`responses.py`](../../ai-service/app/suggestions/api/responses.py) |
| `contracts` | OpenAPI schemas and example payload | [`backend.openapi.yaml`](../../contracts/backend.openapi.yaml), [`ready.json`](../../contracts/examples/getSuggestionDeveloperDetails/ready.json) |
| `backend` DB migration | Creates `adaptive_masking_executions` table, indexes, and `supportiq_app` grants | [`r0004_adaptive_masking.py`](../../backend/app/migrations/versions/r0004_adaptive_masking.py) |
| `backend` store & API | `PostgresSuggestionStore.load_developer_details()` and `GetSuggestionDeveloperDetails` | [`suggestion_store.py`](../../backend/app/suggestions/adapters/suggestion_store.py), [`console.py`](../../backend/app/tickets/api/console.py) |
| `frontend` UI | `useDeveloperDetails`, `DeveloperDetailsModal`, and tab components | [`developer-details-modal.tsx`](../../frontend/src/features/console-tickets/components/developer-details-modal.tsx), [`use-developer-details.ts`](../../frontend/src/features/console-tickets/api/use-developer-details.ts) |

## Execution flow

1. **Trace construction (`ai-service`):**
   - `ReleasePipeline` records `StageTimings` (`norm_ms`, `masking_ms`, `distilbert_ms`, `intent_ms`, `retrieval_ms`, `writer_ms`, `grounding_ms`, `judge_ms`, `gates_ms`, `regen_ms`) and `RegenAttemptRecord` items.
   - `build_pipeline_trace()` assembles ordered `TraceStage` entries: `text_normalization`, `adaptive_masking`, `distilbert_inference`, `intent_classification`, `knowledge_retrieval`, `draft_generation`, `grounding_validation`, `llm_judge`, `critical_gates`, `regeneration`, and `final_decision`.
   - `_masking_stage()` maps `AdaptiveMaskingResult.execution_status` to stage `status` (`EXECUTED` → `SUCCESS`, `SKIPPED` → `SKIPPED`, `FAILED` → `FAILED`, `NOT_CONFIGURED` → `NOT_EXECUTED`) and sets `distilbert_inference.inputs.masked_input_used` to `bool(masking and masking.executed)`.
2. **Persistence (`backend`):**
   - `ai_service_payloads.py` parses `adaptive_masking`, `evaluation`, and `pipeline_trace` from the `ai-service` response.
   - `PostgresSuggestionStore` persists the `adaptive_masking_executions` row (linked to `suggestion_id` and `ticket_id`) and stores `evaluation` / `pipeline_trace` in the draft `suggestion_parts` JSON payload.
3. **Retrieval (`backend`):**
   - `GET /v1/console/tickets/{ticket_id}/suggestions/{suggestion_id}/developer-details` authenticates the session and authorizes `OperationId.GET_CONSOLE_TICKET` (`staff` and `manager` only).
   - `PostgresSuggestionStore.load_developer_details()` loads the `adaptive_masking_executions` row (falling back to draft part or historical placeholder if absent) and extracts `evaluation` and `pipeline_trace`.
4. **Display (`frontend`):**
   - When Dev mode is enabled in `/console`, `DeveloperDetailsPanel` opens `DeveloperDetailsModal`, which fetches via `useDeveloperDetails()` and renders three tabs: **Pipeline Trace**, **Adaptive Masking**, and **LLM Judge**.

## Data structures and contracts

- **OpenAPI schemas (`contracts/schemas/`):**
  - [`PipelineTrace.yaml`](../../contracts/schemas/PipelineTrace.yaml) and [`TraceStage.yaml`](../../contracts/schemas/TraceStage.yaml): stage statuses (`SUCCESS`, `SKIPPED`, `FAILED`, `NOT_EXECUTED`), `stage_durations`, `inputs`, `outputs`, `reason`, `error_details`.
  - [`AdaptiveMaskingExecution.yaml`](../../contracts/schemas/AdaptiveMaskingExecution.yaml): `masking_execution_id`, `execution_status` (`EXECUTED`, `SKIPPED`, `FAILED`, `NOT_CONFIGURED`), `original_input`, `transformed_input`, `tokens`, `masked_token_indices`, `protected_tokens`, `token_importance`, `protection_reasons`, entropies, rates, `skip_reason`, `failure_reason`.
  - [`JudgeEvaluation.yaml`](../../contracts/schemas/JudgeEvaluation.yaml), [`JudgeScores.yaml`](../../contracts/schemas/JudgeScores.yaml), [`RegenerationAttempt.yaml`](../../contracts/schemas/RegenerationAttempt.yaml).
- **Database table (`adaptive_masking_executions`):** Defined in [`r0004_adaptive_masking.py`](../../backend/app/migrations/versions/r0004_adaptive_masking.py) with `CHECK` constraints on `execution_status` and `execution_duration_ms >= 0`, indexed by `(ticket_id, created_at)` and `(suggestion_id)`.

## Configuration

No new environment variables are introduced specifically for trace assembly or developer details. Visibility in `frontend` uses the existing Dev mode setting (`supportiq_dev_mode` / `VITE_DEV_MODE_AVAILABLE`).

## Failure handling and edge cases

- **Failed masking visibility:** When adaptive masking fails (`FAILED`), `_masking_stage()` sets `status="FAILED"` and `error_details=masking.failure_reason`, while `distilbert_inference.inputs.masked_input_used` is `False`. Failed masking is never reported as `SUCCESS`.
- **Historical or missing records:** In `PostgresSuggestionStore.load_developer_details()`, if `adaptive_masking_executions` has no row (e.g., suggestions created before `r0004_adaptive_masking`), `suggestion_store.py` falls back to any `adaptive_masking` embedded in the draft part or `_historical_masking_payload()`.
- **Corrupted stored payload:** If stored draft JSON fails contract parsing (`_extract_draft_observability`), `has_defect` is returned as `True` and `DeveloperDetailsModal` displays a warning banner while still rendering available fields.
- **Missing suggestion or unauthorized role:** Non-support roles (`customer`, `admin`) receive `403`; unknown `(ticket_id, suggestion_id)` raises `TicketNotFoundError` (`404`).

## Testing and verification

- **`ai-service` trace & masking metadata tests:**

  ```bash
  cd ai-service
  uv run pytest tests/unit/suggestions/test_release_pipeline.py tests/unit/suggestions/test_runtime_judge.py -v
  ```

- **`backend` developer-details authorization & store tests:**

  ```bash
  cd backend
  uv run pytest tests/unit/tickets/test_developer_details.py -v
  ```

- **`contracts` schema & example validation (requires Node `>=22.12.0`, or `NODE_OPTIONS="--experimental-strip-types"` on Node `22.11.0`):**

  ```bash
  cd contracts
  pnpm run check
  ```

- **`frontend` type, lint, boundary, and generated-client checks:**

  ```bash
  cd frontend
  pnpm run check
  ```

  Note: `backend` PostgreSQL migration/round-trip tests require a running PostgreSQL 17 instance (`DATABASE_URL_OWNER` / `DATABASE_URL_APP`), and `frontend` `pnpm test` (`jsdom`) requires Node `>=22.12.0`.

## Extension and maintenance

- **Adding a new trace stage:** Add the timing field to `StageTimings` and the stage dictionary to `build_pipeline_trace()` in [`trace_builder.py`](../../ai-service/app/suggestions/application/trace_builder.py), then update [`TraceStage.yaml`](../../contracts/schemas/TraceStage.yaml) / [`PipelineTrace.yaml`](../../contracts/schemas/PipelineTrace.yaml) via the contract-first process before regenerating models (`uv run datamodel-codegen`, `pnpm run generate`).
- **Adding a new modal tab:** Add the tab entry in [`developer-details-modal.tsx`](../../frontend/src/features/console-tickets/components/developer-details-modal.tsx) and keep `frontend` feature boundaries intact (`depcruise`).
