# Runtime LLM-as-a-Judge and regeneration

> **Status:** Active · **Owner:** ai-service · **Last reviewed:** 2026-11-30

This guide explains how SupportIQ evaluates every grounded draft with a second Gemini call (`GeminiJudgeClient`), enforces non-compensable critical score gates, performs bounded single-attempt regeneration on `FAIL`, and fails closed when the judge or budget fails. It targets developers working on `ai-service` drafting and grounding.

## Overview

Deterministic citation checks verify that cited source IDs exist, but cannot detect subtle unsupported claims, tone/intent misalignment, or policy violations. The runtime LLM-as-a-Judge evaluates each draft against the customer message, retrieved policy snippets, and order facts before returning a `DraftReady` outcome to `backend`.

- **Problem solved:** Catches semantic hallucinations, policy violations, and missing evidence before a draft reaches staff in `/console`.
- **Previous behavior:** `ReleasePipeline` returned `DraftReady` immediately after `check_draft()` passed, using a per-call budget only for `BudgetedDraftWriter`.
- **New behavior:** Both `BudgetedDraftWriter` and `GeminiJudgeClient` share a single `RequestBudget` (NFR-07, default `10,000 ms`). Grounded drafts are evaluated by the judge, gated by `apply_critical_gates()`, and either approved (`PASS`), surfaced with a `judge_flagged` warning (`FLAG`), abstained/clarified (`INSUFFICIENT`), or regenerated once (`FAIL`).
- **Out of scope:** Automatic customer sending (staff still approve every reply), changing `requires_authority` (authority comes only from routing, FR-06), or multi-turn regeneration beyond 1 retry.

## Architecture

`ReleasePipeline` ([`release_pipeline.py`](../../ai-service/app/suggestions/application/release_pipeline.py)) coordinates `BudgetedDraftWriter` and `GeminiJudgeClient` through domain ports in `app.drafting.domain`. Both `GeminiClient` and `GeminiJudgeClient` share the HTTP transport in `gemini_transport.py`.

```mermaid
flowchart LR
    RP["ReleasePipeline._run_generation_and_judge"] -->|"write(req, budget, min_reserve)"| WR["BudgetedDraftWriter"]
    WR -->|"call()"| GC["GeminiClient"]
    GC -->|"post_generate_content"| GT["gemini_transport"]
    RP -->|"check_draft()"| GR["grounding.check_draft"]
    RP -->|"evaluate(judge_req, timeout)"| JG["GeminiJudgeClient"]
    JG -->|"post_generate_content"| GT
    RP -->|"apply_critical_gates()"| CG["judge.apply_critical_gates"]
    GT -->|"HTTPS (egress allow-listed)"| GEM["Gemini generateContent"]
```

| Component | Responsibility | Source |
|---|---|---|
| Judge domain & gates | `DraftJudge` port, `JudgeStatus`, `InsufficiencyType`, `JudgeVerdict`, `apply_critical_gates()` | [`judge.py`](../../ai-service/app/drafting/domain/judge.py) |
| Shared budget | `RequestBudget` tracking wall-clock deadline and cumulative `TokenUsage` | [`request_budget.py`](../../ai-service/app/drafting/domain/request_budget.py) |
| Shared Gemini transport | `post_generate_content()`, `generation_config()`, HTTP status/retry/usage parsing | [`gemini_transport.py`](../../ai-service/app/drafting/adapters/gemini_transport.py) |
| Judge adapter | `GeminiJudgeClient`: single-attempt structured JSON call and Pydantic `_JudgeOutput` validation | [`gemini_judge.py`](../../ai-service/app/drafting/adapters/gemini_judge.py) |
| Budgeted writer | `BudgetedDraftWriter`: reserves `min_reserve_seconds` (`judge_attempt_timeout_ms`) on attempt 0 retries | [`budgeted_draft_client.py`](../../ai-service/app/drafting/adapters/budgeted_draft_client.py) |
| Pipeline orchestration | `_evaluate_and_handle()`, `_dispatch_verdict()`, `_flagged_outcome()`, `_insufficient_outcome()` | [`release_pipeline.py`](../../ai-service/app/suggestions/application/release_pipeline.py) |

## AI/ML runtime characteristics

- **Model & role:** Uses the configured `GEMINI_MODEL` via `GeminiJudgeClient` with `responseMimeType="application/json"` and `_JUDGE_RESPONSE_SCHEMA` (strict enum/number/boolean schema).
- **Inputs:** Pseudonymized and masked (`mask_personal_data`) customer message and draft text, `cited_source_ids`, `is_clarification`, `policy_sources`, `order_facts`, and `requires_authority`.
- **Outputs:** `JudgeVerdict` containing `status` (`PASS`, `FLAG`, `FAIL`, `INSUFFICIENT`), 5 scores in `[0.0, 1.0]` (`factual_grounding`, `intent_alignment`, `completeness`, `consistency`, `policy_compliance`), `critical_policy_violation`, optional `insufficiency_type`, `issues` (max 5, truncated to 160 chars), `unsupported_claims`, and `TokenUsage`.
- **Execution:** Synchronous `httpx.Client.post()` wrapped in `asyncio.to_thread()` (network-bound). Single attempt only (no internal retries inside `GeminiJudgeClient`).
- **Evaluation:** `apply_critical_gates()` overrides `PASS`/`FLAG` (and `INSUFFICIENT` if `critical_policy_violation` is true) to `FAIL` whenever `critical_policy_violation` is `True` or `factual_grounding < judge_critical_score_min` or `policy_compliance < judge_critical_score_min`.

## Execution flow

```mermaid
sequenceDiagram
    participant RP as ReleasePipeline
    participant WR as BudgetedDraftWriter
    participant JG as GeminiJudgeClient

    RP->>WR: write(request, budget, min_reserve=2.5s)
    WR-->>RP: WrittenDraft
    RP->>RP: check_draft() + mask_personal_data(reply.text)
    RP->>JG: evaluate(judge_req, min(2.5s, budget.remaining()))
    alt JudgeCallError or budget exhausted
        JG-->>RP: JudgeCallError
        RP-->>RP: NoDraft (llm_unavailable / llm_invalid_output / budget_exceeded)
    else JudgeVerdict returned
        RP->>RP: apply_critical_gates(verdict, 0.7)
        alt PASS
            RP-->>RP: DraftReady
        else FLAG (attempt 0)
            RP-->>RP: DraftReady + warning(judge_flagged) + staff_note
        else INSUFFICIENT (missing_customer_info & is_clarification, attempt 0)
            RP-->>RP: DraftReady (is_clarification=True)
        else INSUFFICIENT (missing_source_evidence)
            RP-->>RP: NoDraft (ABSTAINED, missing_information)
        else FAIL (attempt 0 and budget.can_run(4.0s))
            RP->>WR: write(request + RegenerationFeedback, min_reserve=0)
            RP->>JG: evaluate(new_draft)
            Note over RP: Second FAIL -> NoDraft (grounding_failed)
        else FAIL (no budget or attempt 1)
            RP-->>RP: NoDraft (grounding_failed)
        end
    end
```

1. **Drafting with reserve:** On `regen_count == 0`, `_run_generation_and_judge()` passes `min_reserve_seconds = judge_attempt_timeout_seconds` (`2.5s`) to `BudgetedDraftWriter.write()` so writer retries do not starve the judge.
2. **Grounding check:** `check_draft()` validates citations and `contract_usage()`. If it fails, the judge is skipped and `NoDraft` is returned.
3. **Judge call:** `_evaluate_and_handle()` masks `ctx.reply.text` via `self._masked()`, checks `ctx.budget.exhausted()`, and calls `ctx.judge.evaluate()` with `timeout = min(judge_attempt_timeout_seconds, ctx.budget.remaining())`.
4. **Verdict dispatch (`_dispatch_verdict`):**
   - `PASS`: returns `DraftReady` with `evaluation` and `pipeline_trace`.
   - `FLAG` (on `regen_count == 0`): appends an `AnalysisWarning` with `reason_code="judge_flagged"` and a validated `staff_note`; returns `DraftReady`.
   - `INSUFFICIENT`: if `regen_count == 0`, `insufficiency_type == MISSING_CUSTOMER_INFO`, and `reply.is_clarification`, returns `DraftReady`; otherwise validates `staff_note` and returns `NoDraft` (`ABSTAINED`, `missing_information`).
   - `FAIL`: if `regen_count == 0` and `budget.can_run(judge_min_regen_remaining_seconds)` (`4.0s`), builds `RegenerationFeedback` (masking any personal data in `issues` and `unsupported_claims`) and runs `_run_generation_and_judge()` once with `regen_count=1`. Otherwise returns `NoDraft` (`LLM_UNAVAILABLE`, `grounding_failed`).

## Data structures and contracts

- **Domain types:** `JudgeVerdict`, `JudgeScores`, `RegenerationFeedback`, `JudgeCallError` ([`judge.py`](../../ai-service/app/drafting/domain/judge.py)).
- **Contract schema:** `build_judge_evaluation()` in [`trace_builder.py`](../../ai-service/app/suggestions/application/trace_builder.py) produces [`JudgeEvaluation.yaml`](../../contracts/schemas/JudgeEvaluation.yaml), including `verdict`, `initial_verdict`, `has_critical_gate_override`, `scores` ([`JudgeScores.yaml`](../../contracts/schemas/JudgeScores.yaml)), `can_pass_critical_gates`, `final_decision`, and `regeneration_attempts` ([`RegenerationAttempt.yaml`](../../contracts/schemas/RegenerationAttempt.yaml)).
- **Reason codes added to [`AiReasonCode.yaml`](../../contracts/schemas/AiReasonCode.yaml):** `judge_flagged` and `budget_exceeded`.

## Configuration

All settings are defined on `Settings` in [`settings.py`](../../ai-service/app/platform/settings.py) and validated at startup:

| Variable | Purpose | Default | Valid range | Required? |
|---|---|---|---|---|
| `LLM_BUDGET_MS` | Shared wall-clock budget for writer + judge + regeneration | `10000` | `1` to `10000` (ms) | No |
| `JUDGE_ATTEMPT_TIMEOUT_MS` | Timeout per judge call (also writer `min_reserve_seconds` on attempt 0) | `2500` | `1` to `LLM_BUDGET_MS` | No |
| `JUDGE_MIN_REGEN_REMAINING_MS` | Minimum remaining budget required to start regeneration on `FAIL` | `4000` | `1` to `LLM_BUDGET_MS` | No |
| `JUDGE_CRITICAL_SCORE_MIN` | Minimum `factual_grounding` and `policy_compliance` score to avoid `FAIL` | `0.7` | `0.0` to `1.0` | No |
| `JUDGE_MAX_OUTPUT_TOKENS` | `maxOutputTokens` for judge `generateContent` calls | `256` | `>= 1` | No |

Startup validation (`_llm_values_fit_together`) rejects `judge_attempt_timeout_ms > llm_budget_ms` or `judge_min_regen_remaining_ms > llm_budget_ms`.

## Failure handling and edge cases

- **Fail-closed guarantee:** Any `GeminiCallError` (HTTP timeout, 429/5xx, egress refusal, malformed provider JSON), Pydantic `ValidationError` on `_JudgeOutput` (including `INSUFFICIENT` without `insufficiency_type`), or `timeout_seconds <= 0` raises `JudgeCallError` and results in `NoDraft` (`llm_unavailable`, `llm_invalid_output`, or `budget_exceeded`). A failed or unavailable judge never approves a draft.
- **Staff note placeholder guard:** `_validated_staff_note()` verifies `placeholders_in(note) <= placeholders_in(prompt_message)`; if the judge introduces an unknown placeholder, the pipeline fails closed to `NoDraft` (`llm_invalid_output`).
- **Flagged/insufficient on regeneration (`regen_count == 1`):** `FLAG` on `regen_count == 1` falls through to `_grounding_failed_outcome()` (`NoDraft`, `grounding_failed`) rather than surfacing a flagged draft after regeneration.
- **Timeout behavior:** `httpx.Timeout(timeout_seconds)` applies per socket phase (connect/read/write/pool), so one slow socket phase can slightly exceed the remaining `RequestBudget`; `ctx.budget.exhausted()` is re-checked immediately after `evaluate()` returns.

## Testing and verification

Run the judge unit and pipeline tests from `ai-service/`:

```bash
cd ai-service
uv run pytest tests/unit/drafting/test_gemini_judge.py tests/unit/suggestions/test_runtime_judge.py tests/unit/suggestions/test_grounding_hardening.py -v
```

- **Mocked HTTP/transport tests (`test_gemini_judge.py`):** Verify `_JudgeOutput` schema rejection, `INSUFFICIENT` validation, `timeout_seconds <= 0` → `BUDGET_EXCEEDED`, and error mapping to `UNAVAILABLE`/`INVALID_OUTPUT`.
- **Pipeline state-machine tests (`test_runtime_judge.py`):** Verify `PASS`, `FLAG` warning/staff note, `FAIL` → single regeneration → `PASS`/`FAIL`, `INSUFFICIENT` clarification vs abstention, critical gate overrides, `requires_authority` preservation, and fail-closed `JudgeCallError` handling.
- **Live Gemini integration:** Not covered by unit tests; requires a valid `GEMINI_API_KEY` and egress access to `generativelanguage.googleapis.com`.

## Extension and maintenance

- **Adding a new judge backend:** Implement the `DraftJudge` protocol ([`judge.py`](../../ai-service/app/drafting/domain/judge.py)) and wire it in [`release_assets.py`](../../ai-service/app/composition_root/release_assets.py).
- **Adjusting critical gates:** Edit `apply_critical_gates()` in [`judge.py`](../../ai-service/app/drafting/domain/judge.py) and keep `can_pass_critical_gates` in [`trace_builder.py`](../../ai-service/app/suggestions/application/trace_builder.py) aligned.
- **Constraint to preserve:** Never allow `DraftJudge` to set or clear `requires_authority` (FR-06) or return a `DraftReady` outcome when `evaluate()` fails.
