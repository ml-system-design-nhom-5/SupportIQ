# Design: Runtime LLM-as-a-Judge Evaluator in ai-service

- **Status:** In review
- **Owner:** FatPandaC8
- **Reviewers:** Goldfish review panel (egm-review)
- **Last reviewed:** 2026-12-10
- **Related:** [Requirements](../product/requirements.md) (FR-03, FR-04, FR-06, NFR-07, NFR-08), [Errors and reliability](../rules/errors-and-reliability.md) (ERR-10), [Security and privacy](../rules/security-and-privacy.md) (SEC-06, SEC-24, SEC-25, SEC-26, SEC-40), [Logging and observability](../rules/logging-and-observability.md) (LOG-09 to LOG-12, LOG-20, LOG-29), [ADR-0010](../decisions/0010-pseudonymization-and-egress-control.md)

## Summary

SupportIQ's `ai-service` generates customer reply drafts inside [release_pipeline.py](../../ai-service/app/suggestions/application/release_pipeline.py) and validates them with deterministic rules (`check_placeholders` and `check_grounding` in [grounding.py](../../ai-service/app/suggestions/domain/grounding.py)). This design adds a synchronous runtime LLM-as-a-Judge Evaluator (`DraftJudge`) inside `ai-service` that runs after every draft passes `check_placeholders` and `check_grounding`. The Evaluator scores five criteria with non-compensable critical gates on factual grounding and policy compliance, allows at most one budget-gated regeneration on `FAIL`, abstains by default on `INSUFFICIENT`, fails closed on technical errors, and maps verdicts into the existing `DraftOutcome` contract using a new warning-only `judge_flagged` reason code.

**Revision of 2026-12-10.** This revision records what [ADR-0044](../decisions/0044-a-gemini-api-key-of-its-own-for-the-runtime-judge.md) and [ADR-0045](../decisions/0045-deferred-runtime-judge.md) changed, as the Follow-ups of ADR-0045 ask. The judge sends only its own key, the required setting `judge_gemini_api_key`, which must differ from `gemini_api_key`. `BudgetedDraftJudge` retries a technical failure within `llm_max_attempts` (2 by default) and the shared budget, and gives each attempt at most `judge_attempt_timeout_ms` (4 500 ms by default) ([`settings.py`](../../ai-service/app/platform/settings.py), [`release_assets.py`](../../ai-service/app/composition_root/release_assets.py)). With `judge_deferral_enabled`, which is `false` by default, a first draft whose judge cannot start or fails technically is returned as `draft_ready` with `judgment_status: pending`, and `backend` asks for the verdict later through `createDraftJudgment` ([deferred runtime judge design](deferred-runtime-judge.md)). A regenerated draft whose judge fails still fails closed. The decisions that this revision replaces are under [Alternatives considered](#before-the-revision-of-2026-12-10).

## Goals and non-goals

### Goals

- Evaluate every draft that passes `check_placeholders` and `check_grounding` with `DraftJudge` before returning it from `ai-service`.
- Enforce `factual_grounding` and `policy_compliance` as non-compensable critical gates.
- Permit at most one regeneration attempt on `FAIL` when sufficient shared request budget remains; never auto-regenerate on `INSUFFICIENT`.
- Enforce one shared 10,000 ms `RequestBudget` (`NFR-07`) and cumulative `LlmUsage` accounting across generation, evaluation, and optional regeneration.
- Retry a transient technical Evaluator error within `llm_max_attempts` and the shared budget. When the Evaluator still fails (timeout, provider error, malformed JSON, invalid enum) or cannot start, fail closed by returning `NoDraft(status="llm_unavailable")`; with `judge_deferral_enabled`, return a first draft as `draft_ready` with `judgment_status: pending` instead ([deferred runtime judge design](deferred-runtime-judge.md)).
- Preserve `DraftOutcome` discriminated union statuses (`draft_ready`, `abstained`, `escalation_recommended`, `llm_unavailable`) and add `judge_flagged` via the contract-first process.

### Non-goals

- Modifying the DistilBERT intent classifier, retrieval algorithm, or routing thresholds.
- Creating a separate Evaluator microservice, database, or message queue.
- Granting `DraftWriter` or `DraftJudge` database access, SQL execution, or customer-reply tools.
- Exposing internal per-criterion scores or raw judge reasoning in the public v1 `DraftOutcome` HTTP payload.
- Redesigning offline evaluation scripts in `eval/scripts/` or `pipeline/evaluation/`.

## Background

Auditing `check_placeholders` and `check_grounding` in [grounding.py](../../ai-service/app/suggestions/domain/grounding.py) confirms five failure modes that deterministic checks cannot detect reliably:

1. **Semantic contradiction or misrepresentation of KB snippets:** `check_grounding` verifies that `[S1]` tags match `policy_sources` IDs, but never checks whether the draft text agrees with or contradicts `PolicySource.snippet`.
2. **Non-regex factual commitments:** `_FACTUAL_COMMITMENT` only matches currency amounts, time durations, and specific keywords (`refund`, `return window`, `fee`, `warranty`). Other uncited claims under `uncited_segment_max_chars` pass unchecked.
3. **Intent misalignment and omission:** neither `check_placeholders` nor `check_grounding` inspects `request.intent` or `request.message`, so off-topic drafts or drafts omitting critical eligibility conditions pass.
4. **Cross-paragraph self-contradiction:** Paragraphs are validated independently (`_segment`), leaving contradictions between paragraphs or subtle conflicts with `order_facts` (beyond `_states_value` substring checks) undetected.
5. **Unauthorized commitments (`requires_authority`):** `check_grounding` receives `DraftRequest.requires_authority`, but implements no check on whether the draft makes unauthorized refund promises or policy exceptions when manager approval is required (`FR-06`).

Do not replace `check_placeholders` and `check_grounding` with an LLM because they run in-process without network or LLM calls, catching structural, placeholder (`SEC-06`), and exact `OrderFact` errors deterministically before spending LLM tokens.

## Design

### Components and responsibilities

All Evaluator components live inside `ai-service`:

- **`RequestBudget`** (new domain helper in `app/drafting/domain/request_budget.py`): Holds a single shared `monotonic()` deadline (`10_000 ms` total per `NFR-07`) and accumulates `TokenUsage` across every LLM call in one request. Both `BudgetedDraftWriter` and `GeminiJudgeClient` compute per-attempt `timeout_seconds = min(step_attempt_timeout, budget.remaining())`.
- **Shared Gemini transport helper** (extracted in `app/drafting/adapters/`): Reuses `GeminiClient`'s `generateContent` HTTP call, `x-goog-api-key` header handling, Gemini 2.5 vs. Gemini 3 config branching, and `GeminiCallError` status/quota mapping (`SEC-40` egress allow-listed `httpx.Client` and `Clock`).
- **`DraftJudge`** (new domain port in `app/drafting/domain/judge.py`) and **`GeminiJudgeClient`** (new adapter in `app/drafting/adapters/gemini_judge.py`): Uses the shared transport helper with `responseMimeType="application/json"`, strict `responseSchema` (`SEC-25`), `judge_max_output_tokens=256`, and `temperature=0` (where supported; thinking config for Gemini 3). Sends only `judge_gemini_api_key` (ADR-0044). Reuses the single configured `gemini_model` and `TokenPrices` for v1.
- **`BudgetedDraftJudge`** ([budgeted_draft_judge.py](../../ai-service/app/drafting/adapters/budgeted_draft_judge.py)): Wraps `GeminiJudgeClient` and retries a transient failure within `llm_max_attempts` (2 by default) and the shared `RequestBudget`, giving each attempt at most `judge_attempt_timeout_ms` (4 500 ms by default).
- **`ReleasePipeline`** ([release_pipeline.py](../../ai-service/app/suggestions/application/release_pipeline.py)):
  - Reserves one judge attempt, `judge_attempt_timeout_ms`, during `Generation 1` retries so `DraftWriter` retries cannot starve `Evaluation 1`.
  - Runs `mask_personal_data()` before every downstream LLM call (`written_draft.text` and `regeneration_feedback`, `SEC-06`).
  - Synthesizes `staff_note` deterministically in domain code from structured `JudgeVerdict` fields (`failed_criteria`, `insufficiency_type`, bounded `issues`) using fixed templates, validates `placeholders_in(staff_note) <= placeholders_in(request.message)` (`ADR-0010`, failing closed with `llm_invalid_output`) and `1 <= len(staff_note) <= 1000`, and passes `staff_note` to `_details()` and `_no_draft()`.
  - Reads cumulative `TokenUsage` from `RequestBudget` and sums all LLM call durations into `StepLatencies.llm_ms` for both `DraftReady` and `NoDraft`.
  - Preserves `analysis.routing.reason_codes` and `authority_required` independently of `DraftJudge` (`SEC-26`).

### Flow

```mermaid
flowchart TD
    Start["Routing == draft"] -->|suggestion input| Budget["Initialize RequestBudget (10,000 ms)"]
    Budget -->|budget + DraftRequest| Gen1["Generation 1 (DraftWriter)"]
    Gen1 -->|LlmCallError| NoDraftErr["NoDraft (llm_unavailable / budget_exceeded)"]
    Gen1 -->|DraftReply| Det1["check_placeholders() and check_grounding()"]
    Det1 -->|Fail or Unanswerable| NoDraftDet["NoDraft (grounding_failed / llm_invalid_output / abstained)"]
    Det1 -->|Pass + mask_personal_data| Judge1["Evaluation 1 (BudgetedDraftJudge, up to llm_max_attempts)"]

    Judge1 -->|"Cannot start, or Timeout / HTTP Error / Invalid JSON after the retries"| DeferCheck{"judge_deferral_enabled?"}
    DeferCheck -->|No| FailClosed["Fail closed: NoDraft (llm_unavailable / llm_invalid_output / budget_exceeded)"]
    DeferCheck -->|Yes| Pending["DraftReady (judgment_status: pending); backend asks createDraftJudgment later"]
    Judge1 -->|PASS| ReadyPass["Response Handler (preserve requires_authority) -> DraftReady"]
    Judge1 -->|FLAG| ReadyFlag["Response Handler -> DraftReady + judge_flagged warning + staff_note"]
    Judge1 -->|INSUFFICIENT| InsuffCheck{"insufficiency_type?"}
    InsuffCheck -->|missing_source_evidence| Abstain["NoDraft (abstained) + staff_note"]
    InsuffCheck -->|missing_customer_info & is_clarification=True| ReadyClarify["Response Handler -> DraftReady (is_clarification=True)"]
    InsuffCheck -->|missing_customer_info & is_clarification=False| Abstain

    Judge1 -->|FAIL| BudgetCheck{"budget.remaining() >= 4,000 ms?"}
    BudgetCheck -->|No| RejectGrounding["Reject: NoDraft (judge_rejected)"]
    BudgetCheck -->|Yes| Gen2["Generation 2 (with bounded RegenerationFeedback)"]
    Gen2 -->|LlmCallError| NoDraftErr
    Gen2 -->|DraftReply| Det2["check_placeholders() and check_grounding()"]
    Det2 -->|Fail or Unanswerable| NoDraftDet
    Det2 -->|Pass + mask_personal_data| Judge2["Evaluation 2 (BudgetedDraftJudge, up to llm_max_attempts)"]
    Judge2 -->|PASS| ReadyPass
    Judge2 -->|FLAG / FAIL / INSUFFICIENT| RejectGrounding
    Judge2 -->|"Cannot start, or Timeout / HTTP Error / Invalid JSON after the retries (never deferred)"| FailClosed
```

### Data and contracts

- **`JudgeRequest` (Input):** `masked_message` (`masked.text`), `intent`, `written_draft` (masked `text`, `cited_source_ids`, `is_clarification`), `policy_sources`, `order_facts`, and `requires_authority`, serialized as JSON in `contents` (`SEC-24`).
- **`JudgeVerdict` (Structured Output):**
  - `status`: `PASS | FLAG | FAIL | INSUFFICIENT`
  - `insufficiency_type`: `missing_source_evidence | missing_customer_info | null` (required when `INSUFFICIENT`)
  - `scores`: `{factual_grounding, intent_alignment, completeness, consistency, policy_compliance}` (each `0.0..1.0`)
  - `critical_policy_violation`: `bool`
  - `issues`: `list[str]` (`maxItems: 5`, `maxLength: 160` each)
  - `unsupported_claims`: `list[str]` (`maxItems: 5`, `maxLength: 160` each)
  - No `reasoning` field in runtime `responseSchema` (reduces output tokens; `reasoning` is reserved for offline evaluation only).
- **Non-compensable critical gate (enforced in domain code):** If `scores.factual_grounding < 0.7`, `scores.policy_compliance < 0.7`, or `critical_policy_violation` is `True`, domain validation forces `status = FAIL` regardless of other scores.
- **`RegenerationFeedback`:** Derived in domain code as `{failed_criteria: list[str], issues: list[str], unsupported_claims: list[str]}` (with `issues` and `unsupported_claims` masked via `mask_personal_data()`), serialized inside `contents` JSON.
- **API Contract Mapping (`DraftOutcome`):**

| Internal Judge status | External `DraftOutcome` | `ReasonCode` / `AnalysisWarning` |
|---|---|---|
| `PASS` | `DraftReady` (`draft_ready`) | Existing routing codes |
| `FLAG` | `DraftReady` (`draft_ready`) | `AnalysisWarning(warning_id=f"warning-{n}", reason_code="judge_flagged")` + `staff_note` |
| `FAIL` (exhausted or budget skipped) | `NoDraft` (`llm_unavailable`) | `judge_rejected` |
| `INSUFFICIENT` (`missing_source_evidence` or non-clarification) | `NoDraft` (`abstained`) | `missing_information` / `no_valid_document` + `staff_note` |
| `INSUFFICIENT` (`missing_customer_info` & `is_clarification=True`) | `DraftReady` (`is_clarification=True`) | `missing_information` |
| Technical Judge error after the retries / wall-clock overrun | `NoDraft` (`llm_unavailable`) | `llm_unavailable`, `llm_invalid_output`, or `budget_exceeded` |
| Technical Judge error, or the Judge cannot start, on the first draft with `judge_deferral_enabled` | `DraftReady` (`draft_ready`, `judgment_status: pending`) | `judge_pending`, added by `backend` ([deferred runtime judge design](deferred-runtime-judge.md)) |

- **Contract-first updates:** Add `judge_flagged` to [AiReasonCode.yaml](../../contracts/schemas/AiReasonCode.yaml) and `JUDGE_FLAGGED = "judge_flagged"` to [labels.py](../../backend/app/suggestions/domain/labels.py) (required because `ai_service_payloads.py:_to_reason_code()` maps into a closed `StrEnum`). Because `judge_flagged` is a warning-only code (emitted in `Analysis.warnings`, not `Routing.reason_codes` or `DraftOutcomeFields.reason_codes`), exclude it from `AiServiceReasonCode` alongside the backend-only codes or update `maxItems` on both `Routing.reason_codes` and `DraftOutcomeFields.reason_codes` in [ai-service.openapi.yaml](../../contracts/ai-service.openapi.yaml). Document post-drafting warnings on `createDraft`'s embedded `Analysis.warnings`, and use sequential `warning_id` (`f"warning-{len(analysis.warnings) + 1}"`) via `dataclasses.replace(analysis, warnings=...)`.

### Errors and guardrails

`RequestBudget` enforces a shared `10_000 ms` deadline (`NFR-07`). Because `httpx.Timeout` applies per socket phase, `ReleasePipeline` checks `budget.remaining() <= 0` after every call and fails closed on overrun.

| Failure | Behavior | Test |
|---|---|---|
| `check_placeholders` or `check_grounding` fails | Skip `DraftJudge`; return existing `NoDraft` (`grounding_failed` / `llm_invalid_output`) | Unit test: a failure of `check_placeholders` or `check_grounding` skips Judge |
| `DraftJudge` transient error with attempts and budget left | Retry within `llm_max_attempts`, each attempt at most `judge_attempt_timeout_ms` | Unit test: Judge retry |
| `DraftJudge` timeout / HTTP error / overrun after the retries | Fail closed: `NoDraft(llm_unavailable)` with `llm_unavailable` or `budget_exceeded`; with `judge_deferral_enabled`, a first draft is returned pending instead | Unit test: Judge timeout & overrun; deferral |
| `DraftJudge` malformed JSON / invalid enum after the retries | Fail closed: `NoDraft(llm_unavailable)` with `llm_invalid_output`; with `judge_deferral_enabled`, a first draft is returned pending instead | Unit test: invalid JSON/enum; deferral |
| Critical score `< 0.7` or `critical_policy_violation` | Force `FAIL` regardless of other scores | Unit test: critical gate non-compensable |
| `FAIL` with `budget.remaining() < 4_000 ms` | Skip `Generation 2`; return `NoDraft(llm_unavailable, judge_rejected)` | Unit test: insufficient regen budget |
| `Evaluation 2` returns non-`PASS` | Reject: `NoDraft(llm_unavailable, judge_rejected)` (max 1 regen) | Unit test: regen `FLAG`/`FAIL` rejected |
| `INSUFFICIENT` (`missing_source_evidence`) | No regen; return `NoDraft(abstained)` with `staff_note` | Unit test: `INSUFFICIENT` no regen |
| `staff_note` has unknown placeholder (`ADR-0010`) | Fail closed: `NoDraft(llm_unavailable, llm_invalid_output)` | Unit test: `staff_note` placeholder check |

## Alternatives considered

### Before the revision of 2026-12-10

The judge sent the key of the drafts, made one attempt (`max_attempts=1`) of at most `judge_attempt_timeout_ms=2_500`, had `min_judge_ms = 2_500` reserved during the retries of the draft, and every technical failure of the judge discarded the draft with `NoDraft(status="llm_unavailable")`. ADR-0044 and ADR-0045 replaced these decisions; see the revision in the [Summary](#summary).

### Alternative A: Replace `check_placeholders` and `check_grounding` with the LLM-as-a-Judge

- **Pros:** Single verification step; avoids maintaining regex patterns in `grounding.py`.
- **Cons:** Loses deterministic guarantees for placeholder leaks (`SEC-06`), exact `OrderFact` value checks, and citation ID integrity; spends LLM tokens and latency on syntactically broken drafts.
- **Reason for rejection:** Deterministic `check_placeholders` and `check_grounding` run in-process without LLM calls and catch structural/placeholder violations before invoking `DraftJudge`.

### Alternative B: Per-call independent 10-second budgets

- **Pros:** Reuses `BudgetedDraftWriter`'s existing per-call `RetryPolicy` unchanged.
- **Cons:** Up to 4 sequential LLM calls could consume up to 40 s, violating `NFR-07` (10 s LLM step budget) and `NFR-08` (12 s p95 target).
- **Reason for rejection:** Violates `NFR-07` and `NFR-08`; a shared `RequestBudget` deadline is required.

### Alternative C: Reuse `signal_disagreement` for `FLAG` without contract changes

- **Pros:** Zero changes to `contracts/`, `backend`, or generated Pydantic models.
- **Cons:** `signal_disagreement` in `AiReasonCode.yaml` specifically denotes intent-vs-retrieval topic mismatch. Reusing it for Judge `FLAG` warnings corrupts telemetry and misleads staff reports.
- **Reason for rejection:** Adding `judge_flagged` via the contract-first process keeps warning semantics distinct and auditable.

### Alternative D: Add new top-level `DraftOutcome.status` values (`flagged`, `rejected`)

- **Pros:** Exposes Judge verdicts directly as top-level HTTP response statuses.
- **Cons:** Breaking change for `backend` (`ai_service_payloads.py` strict Pydantic validation) and `frontend` ticket console state machines.
- **Reason for rejection:** Unnecessary breaking change for v1; existing `DraftOutcome` statuses with `AnalysisWarning` and `staff_note` express all four Judge outcomes without breaking clients.

## Testing and evaluation

- **Unit & guardrail tests (mocks/stubs for `DraftWriter`, `DraftJudge`, and `Clock`):** Cover all 8 failure/guardrail cases in the table above, plus `PASS`, `FLAG`, `FAIL -> regen -> PASS`, `INSUFFICIENT` (`missing_customer_info` clarification), `requires_authority` isolation (`SEC-26`), and cumulative `LlmUsage` / `StepLatencies` across partial failures.
- **Contract tests:** Validate `judge_flagged` examples and strict parsing in `contracts/` (`pnpm run check`, `pnpm run check:mock`) and `backend` (`pytest tests/unit`).
- **Offline evaluation (before release):** Measure False `PASS` rate, False `FAIL` rate, critical policy violation detection rate, status distribution, p50/p95 latency, regeneration rate, and regeneration success rate on human-reviewed labeled cases.

## Observability

- **Events (`LOG-11`, `LOG-12`):** Add `draft.judged`, `draft.judge_failed`, and `draft.regenerated` to `EventName` and `EVENT_DESCRIPTIONS` in [events.py](../../ai-service/app/platform/domain/events.py). A judge call that fails is recorded by `draft.judge_failed` alone, with `reason_code`, `judge_ms`, and `regen_count`; no `llm.call_failed` or `grounding.check_failed` repeats it ([LOG-17](../rules/logging-and-observability.md), [ERR-05](../rules/errors-and-reliability.md#handling-rules)).
- **Spans (`LOG-20`):** Wrap Judge and regeneration calls in `evaluate_draft` and `regenerate_draft` spans.
- **Attributes (`LOG-10`, `LOG-29`):** Register scalar attributes in `ALLOWED_ATTRIBUTES` in [logging_setup.py](../../ai-service/app/platform/adapters/logging_setup.py): `judge_status`, `judge_ms`, `regen_count`, `regen_outcome`, and integer basis-point scores (`0..1000`, e.g., `factual_grounding_bps`, matching `EventAttributeValue = str | int | bool`). Never log raw messages, drafts, `staff_note`, prompts, or full LLM payloads.

## Security and privacy

- **PII masking (`SEC-06`):** Run `mask_personal_data()` on `request.message`, `written_draft.text`, and `regeneration_feedback` before every LLM call. Never send pseudonym maps to `ai-service` or `DraftJudge`.
- **Prompt injection (`SEC-24`):** Serialize customer text, `policy_sources`, `order_facts`, `written_draft`, and `regeneration_feedback` as JSON data inside `contents`, never in `systemInstruction`. `DraftJudge` has zero database or action tools.
- **Authority isolation (`SEC-26`):** `requires_authority` is set solely by routing; `DraftJudge` never modifies it.
- **`staff_note` placeholder check (`ADR-0010`):** Validate `placeholders_in(staff_note) <= placeholders_in(request.message)` before returning `DraftOutcome`.

## Rollout

1. Update `contracts/schemas/AiReasonCode.yaml`, `contracts/ai-service.openapi.yaml`, and `contracts/examples/`; run `pnpm run check` and `pnpm run check:mock`.
2. Regenerate Pydantic models (`ai-service/app/generated/__init__.py`, `backend/app/suggestions/adapters/generated/__init__.py`) and update `backend/app/suggestions/domain/labels.py`.
3. Implement `RequestBudget`, `DraftJudge`, `GeminiJudgeClient`, `judge-system.txt` prompt asset, `ReleasePipeline` orchestration, and `Settings` / `.env.example` in `ai-service`.
4. Run offline evaluation against human-labeled scenarios before enabling in release manifests.

## Open questions

None. All four initial open questions (`NFR-07` 10,000 ms budget, `4,000 ms` regeneration threshold, rejecting non-`PASS` on `Evaluation 2`, and reusing `gemini_model` in v1) are resolved above and will be calibrated during offline evaluation.

---

## Detailed Implementation Plan

### Target files to create/modify

#### 1. [`AiReasonCode.yaml`](../../contracts/schemas/AiReasonCode.yaml) (Modify)

- **Type / Scope:** Contract Schema
- **Proposed Changes:** Add `judge_flagged` to the `AiReasonCode` enum with a description stating it is a warning-only code emitted when `DraftJudge` flags a draft for staff review.

#### 2. [`ai-service.openapi.yaml`](../../contracts/ai-service.openapi.yaml) & `contracts/examples/` (Modify)

- **Type / Scope:** OpenAPI Contract & Examples
- **Proposed Changes:** Document post-drafting `judge_flagged` warnings on `createDraft`'s embedded `Analysis.warnings`; exclude `judge_flagged` from `AiServiceReasonCode` (or update `maxItems` on both `Routing.reason_codes` and `DraftOutcomeFields.reason_codes`). Add/update example payloads in `contracts/examples/`.

#### 3. [`ai-service/app/generated/__init__.py`](../../ai-service/app/generated/__init__.py), `backend/app/suggestions/adapters/generated/__init__.py`, & [`labels.py`](../../backend/app/suggestions/domain/labels.py) (Modify)

- **Type / Scope:** Generated Contract Models & Backend Domain Enum
- **Proposed Changes:** Regenerate contract models via `datamodel-codegen`. Add `JUDGE_FLAGGED = "judge_flagged"` to `AiReasonCode` in `backend/app/suggestions/domain/labels.py`.

#### 4. `ai-service/app/drafting/domain/judge.py` & `ai-service/app/drafting/domain/request_budget.py` (Create)

- **Type / Scope:** Python Domain Modules
- **Proposed Changes:** Define `JudgeStatus`, `InsufficiencyType`, `JudgeScores`, `JudgeRequest`, `JudgeVerdict` (with non-compensable critical gate check), `RegenerationFeedback`, `JudgeCallError`, `DraftJudge` `Protocol`, and `RequestBudget` (shared `monotonic()` deadline + cumulative `TokenUsage`).

#### 5. [`llm_call.py`](../../ai-service/app/drafting/domain/llm_call.py), [`ai-service/app/drafting/domain/__init__.py`](../../ai-service/app/drafting/domain/__init__.py), & [`ai-service/app/drafting/__init__.py`](../../ai-service/app/drafting/__init__.py) (Modify)

- **Type / Scope:** Python Domain Public API (`ARCH-17`)
- **Proposed Changes:** Add optional `regeneration_feedback: RegenerationFeedback | None = None` to `DraftRequest`. Export `RequestBudget`, `DraftJudge`, `JudgeRequest`, `JudgeVerdict`, `JudgeStatus`, `InsufficiencyType`, `JudgeCallError`, and `RegenerationFeedback` through `app.drafting` public API.

#### 6. [`budgeted_draft_client.py`](../../ai-service/app/drafting/adapters/budgeted_draft_client.py), [`gemini.py`](../../ai-service/app/drafting/adapters/gemini.py), `ai-service/app/drafting/adapters/gemini_judge.py`, & [`prompt_files.py`](../../ai-service/app/drafting/adapters/prompt_files.py) (Create / Modify)

- **Type / Scope:** Python Adapters & Prompt Assets
- **Proposed Changes:** Extract shared `generateContent` transport helper from `gemini.py`; implement `GeminiJudgeClient` (`judge_max_output_tokens=256`, `temperature=0`) and its retry wrapper `BudgetedDraftJudge`; accept optional shared `RequestBudget` and a reservation of one judge attempt (`min_reserve_seconds`) in `BudgetedDraftWriter.write()`; serialize `regeneration_feedback` in `contents` JSON; update `_PROMPT_FILE_NAMES` in `prompt_files.py` and release prompt bundles to include `judge-system.txt`.

#### 7. [`release_pipeline.py`](../../ai-service/app/suggestions/application/release_pipeline.py) (Modify)

- **Type / Scope:** Python Application Service
- **Proposed Changes:** Add `judge: DraftJudge` to `PipelinePorts` and judge settings to `PipelineValues`. In `_drafted()`, initialize `RequestBudget`, run `Generation 1 -> check_placeholders -> check_grounding -> mask_personal_data -> Evaluation 1`, handle `PASS`/`FLAG`/`INSUFFICIENT`/`FAIL` (at most 1 budget-gated regen), synthesize & validate `staff_note` (`ADR-0010`), update `Analysis.warnings` with unique `warning_id`, add `MISSING_INFORMATION` to `_NO_DRAFT_KINDS`, forward `staff_note` and cumulative `LlmUsage`/`StepLatencies` to `_details()`/`_no_draft()`, and emit `LOG-29` telemetry.

#### 8. [`events.py`](../../ai-service/app/platform/domain/events.py), [`logging_setup.py`](../../ai-service/app/platform/adapters/logging_setup.py), [`settings.py`](../../ai-service/app/platform/settings.py), `ai-service/.env.example`, & [`release_assets.py`](../../ai-service/app/composition_root/release_assets.py) (Modify)

- **Type / Scope:** Configuration, Telemetry, & Composition Root
- **Proposed Changes:** Add `draft.judged`, `draft.judge_failed`, `draft.regenerated` to `EventName`/`EVENT_DESCRIPTIONS`; add Judge attributes to `ALLOWED_ATTRIBUTES` in `logging_setup.py`; add typed Judge settings (`llm_budget_ms=10_000`, `judge_attempt_timeout_ms=4_500`, `judge_min_regen_remaining_ms=4_000`, `judge_critical_score_min=0.7`, `judge_max_output_tokens=256`) with `@model_validator` in `settings.py` and `ai-service/.env.example`; wire `GeminiJudgeClient` in `release_assets.py` (`PipelinePorts` and `CandidatePorts`).

#### 9. `ai-service/tests/unit/` & `backend/tests/unit/` (Create / Modify)

- **Type / Scope:** Unit, Guardrail, & Contract Tests
- **Proposed Changes:** Add `ai-service` unit tests with fake `Clock`, `DraftWriter`, and `DraftJudge` covering all 10 required scenarios, `staff_note` `ADR-0010` validation, `RequestBudget` sharing, and cumulative `LlmUsage`. Add `backend` unit tests verifying `judge_flagged` parsing.

### Verification plan

- **Contracts:** `cd contracts && pnpm run check && pnpm run check:mock`
- **AI Service static analysis & unit tests:** `cd ai-service && uv run ruff check . && uv run pyright && uv run lint-imports && uv run pytest tests/unit`
- **Backend contract compatibility tests:** `cd backend && uv run pytest tests/unit`
- **Offline evaluation (before release):** Run labeled scenario evaluation measuring False `PASS` rate, False `FAIL` rate, critical policy detection rate, and p50/p95 latency.
