# Design: Developer observability in dev mode

- **Status:** Approved
- **Owner:** SupportIQ maintainers
- **Reviewers:** Contracts gatekeeper, UI maintainers, security reviewer
- **Last reviewed:** 2026-12-02
- **Related:** [UI rules](../rules/ui.md) (UI-35, UI-36, UI-37, UI-40), [security and privacy](../rules/security-and-privacy.md) (SEC-01, SEC-02, SEC-03, SEC-16, SEC-20), [architecture](../rules/architecture.md) (ARCH-03, ARCH-08, ARCH-12, ARCH-21, ARCH-33), [contracts](../rules/contracts.md) (CON-01, CON-08, CON-19, CON-21, CON-22), [ADR-0012](../decisions/0012-roles-v1.md), [runtime LLM-as-a-Judge design](runtime-llm-evaluator.md)

## Summary

Dev mode ([UI-35](../rules/ui.md#developer-views)) replaces the previous inline collapsible developer panel with a large (~90% viewport) 2-tab modal (**Pipeline Trace**, **LLM Judge**), backed by `GET /console/tickets/{ticket_id}/suggestions/{suggestion_id}/developer-details` (`getSuggestionDeveloperDetails`). It reuses the existing activation mechanism, role checks (`staff` and `manager` only), and design-system components; it adds no second Developer Mode and no new role. The data comes from real recorded executions (`pipeline_trace`, `evaluation`), never from synthesized values. Where a stage did not execute, the UI says `NOT EXECUTED` instead of hiding or fabricating it.

## Goals and non-goals

### Goals

- Show, for one suggestion, a unified pipeline trace covering: text normalization, DistilBERT inference, intent classification, knowledge retrieval, Gemini writer, grounding validation, Gemini judge, critical gates, regeneration, and final decision. Each stage shows its status, duration, inputs, outputs, and error; a stage that did not run shows `NOT EXECUTED`; a failed stage keeps its failure.
- Show the actual Gemini LLM-as-a-Judge evaluation: provider, real model ID, timestamp, initial verdict vs final decision, scores, critical gates, issues, unsupported claims, and regeneration attempts.
- Keep every read behind `backend`, with role checks (`staff` and `manager`); never accept an arbitrary file path from a client.
- Change no customer or staff workflow and no production classifier weights.

### Non-goals

- A second developer mode, a new role, a new sign-in path, or a way to act as another account.
- Editing, re-running, or deleting training data, splits, or artifacts from the UI.
- Sending raw judge prompts, provider credentials, or provider request bodies to `frontend`.

## Background

Two pieces of work exist in the working tree, each with its own draft design:

1. `ai-service` emits `evaluation` (`JudgeEvaluation`) and `pipeline_trace` (`PipelineTrace`) inside `DraftOutcome`, and keeps both in the stored result. See [runtime LLM-as-a-Judge design](runtime-llm-evaluator.md) and [release_pipeline.py](../../ai-service/app/suggestions/application/release_pipeline.py).
2. Dev mode in `frontend` renders `DeveloperDetailsView` from `SuggestionView` ([console-ui design](console-ui.md), [developer-details.ts](../../frontend/src/features/console/model/developer-details.ts)).

Two defects in the working tree block the data path and must be fixed before any view can show real data:

- **The `ai-service` contract is malformed.** In `contracts/ai-service.openapi.yaml`, `llm_usage` lost its description and `pipeline_trace` carries a duplicated `description` key. Code generation from it is unreliable until this is repaired.
- **`backend` models are stale and reject the new fields.** `backend/app/suggestions/adapters/generated/__init__.py` has no `JudgeEvaluation` or `PipelineTrace`, and its models use `extra="forbid"`. A real `createDraft` response that carries `evaluation` or `pipeline_trace` therefore fails strict parsing and becomes `AiServiceContractError`; the suggestion part degrades to `unavailable`. The contract examples were not updated either, so contract tests do not catch it.

## Design

### Components and responsibilities

| Component | Responsibility | Change |
|---|---|---|
| `ai-service` | Execute Gemini writer + judge, and emit `evaluation` and `pipeline_trace` in `DraftOutcome`. | Per-stage trace + judge evaluation fields. |
| `backend` | Parse `DraftOutcome`, and serve `getSuggestionDeveloperDetails` with `staff`/`manager` role checks. | `PostgresSuggestionStore.load_developer_details`, `GetSuggestionDeveloperDetails`. |
| `frontend` | Render the large 2-tab Developer Details modal (`Pipeline Trace`, `LLM Judge`) gated by the existing dev-mode preference. | `DeveloperModal`, `DeveloperDetailsModal`, and tab components. |

### Flow

The suggestion view stays lazy: the developer panel requests the extra data only while it is open and dev mode is on.

```mermaid
sequenceDiagram
    participant U as Staff or manager
    participant F as frontend
    participant B as backend
    participant A as ai-service
    U->>F: open the ticket workspace with dev mode on
    F->>B: getConsoleTicket
    B-->>F: ConsoleTicketView, unchanged
    U->>F: expand "Developer details"
    F->>B: getSuggestionDeveloperDetails(ticket_id, suggestion_id)
    alt the role may read the ticket and the suggestion exists
        B->>B: read suggestion_parts.result, parse JudgeEvaluation and PipelineTrace
        B-->>F: trace stages and judge evaluation
    else the role may not read the ticket
        B-->>F: 403
    else the suggestion has no trace or no evaluation
        B-->>F: 200 with the stages that did run, the rest NOT EXECUTED
    else the stored result no longer matches the contract
        B-->>F: 200 with a defect marker, never a guessed value
    end
```

### Data and contracts

#### `ai-service` contract

Repair, then bump, following [CON-01](../rules/contracts.md#contract-first-process):

- Restore the `llm_usage` description and remove the duplicated `description` on `pipeline_trace`.
- Add `evaluation` and `pipeline_trace` to the examples of `createDraft` that reach the judge, and one example where the judge did not run.
- Add a changelog entry and update the version table in `contracts/README.md`, which still names 1.3.0 and 1.0.0 while the files say 1.4.0 and 1.1.0.
- Regenerate `ai-service` and `backend` models from the repaired file. This is the fix for the stale-model defect.

#### `backend` contract

A new read-only `GET` operation:

| Operation | Path | Returns |
|---|---|---|
| `getSuggestionDeveloperDetails` | `/v1/console/tickets/{ticket_id}/suggestions/{suggestion_id}/developer-details` | `SuggestionDeveloperDetails`: `pipeline_trace` and `evaluation` |

New schemas:

- `SuggestionDeveloperDetails`: `suggestion_id`, `trace_id`, `ticket_id`, `has_defect`, and the optional `pipeline_trace` and `evaluation`. Both are absent when `has_defect` is true. For a draft whose judgment was deferred, `evaluation` is the one of that judgment once its verdict is final ([deferred runtime judge design](deferred-runtime-judge.md)).
- `PipelineTrace`, `TraceStage`, `TraceStageStatus`, and `TraceValue`: `stage_id` (an enum of the ten stages), `name`, `status` (`success`, `failed`, `skipped`, `not_executed`), `duration_ms`, `inputs` and `outputs` (labels, counts, versions, scores, and flags only, never a message or a draft), `failure_reason_code` (an `AiReasonCode`, exactly when `status` is `failed`), and `skip_reason` (an enum, exactly when the stage did not run).
- `JudgeEvaluation`, `JudgeScores`, `JudgeVerdict`, `JudgeCriterion`, and `RegenerationAttempt`: the verdict and the verdict before the critical gates (`pass`, `flag`, `fail`, `insufficient`), the scores, the critical gates, the findings, `evaluated_at`, `execution_duration_ms`, `regeneration_count`, and `final_decision` (an enum). There is no reasoning field: the runtime judge returns none ([runtime LLM-as-a-Judge design](runtime-llm-evaluator.md)).
- A `RegenerationAttempt` holds `original_draft_char_count` and `regenerated_draft_char_count`, the lengths of the two drafts, never their text. A draft that the judge rejected is never shown ([ESC-05](../product/requirements.md#41-escalation-and-fallback-rules)), and the developer details are no exception.

Every enum value is `lower_snake_case` ([CON-18](../rules/contracts.md#naming)), and an absent field replaces `null` ([CON-08](../rules/contracts.md)). `backend` serves the details to `staff` and `manager` by role alone: dev mode is a display preference of the console and grants nothing, so `backend` does not and cannot check it.

Every field carries its data class ([SEC-03](../rules/security-and-privacy.md#data-classification)).

#### `backend` storage

No migration. `backend` already stores the exact `ai-service` body in `suggestion_parts.result` ([suggestion_store.py](../../backend/app/suggestions/adapters/suggestion_store.py)). The new use case parses that value with the regenerated strict models and maps it to the contract. A stored result that no longer parses is a defect marker, not a `500`, because old rows may predate the contract.

### Errors and guardrails

| Failure | Behavior | Test |
|---|---|---|
| The role may not read the ticket | `403`, no data in the body | Integration test per role |
| The suggestion is not the current one, or does not exist | `404` | Integration test |
| The stored result no longer matches the contract, such as a row stored with the text of a rejected draft | `200` with `has_defect: true`, no trace and no evaluation | Unit test with an old row |
| A stage did not run | `status: not_executed` with its `skip_reason` | Unit test per stage |
| A stage failed | `status: failed` with its `failure_reason_code`; later stages stay visible | Unit test |
| The judge call failed | No `evaluation`; the `llm_judge` stage is `failed` with the reason code | Unit test |
| The judge rejected a draft | The regeneration attempt holds the lengths of the drafts, never their text | Unit test |
| The read of the details failed | The modal shows a fixed message, never the error text | Frontend test |

The view is read-only throughout: it never sends a reply, approves a refund, changes an order, or edits data ([FR-04, FR-06](../product/requirements.md), [DATA-23](../rules/data-and-ml.md#splits-and-evaluation-protocol), [DATA-25](../rules/data-and-ml.md#leakage)).

### Alternatives considered

1. **Put the new fields on `SuggestionView`.** Rejected: every staff and manager request would carry judge reasoning and a full trace, whether or not dev mode is on. A lazy developer endpoint keeps the normal payload unchanged and keeps the extra data behind one explicit request.
2. **A separate Developer area in the console.** Rejected: it would duplicate the ticket context and the existing panel.

### Testing and evaluation

- Unit tests for the mapping of `JudgeEvaluation`, and `PipelineTrace`, including absent fields, `skipped` stages, failed stages, and a stored result from before the contract change.
- Contract tests that parse every updated `createDraft` example through the `backend` models; this is the regression test for the stale-model defect.
- Integration tests per role for the new operation, including `403` and `404`.
- Frontend unit tests for both tabs, with a story for each state (loading, empty, error, partial, permission denied) ([UI-23](../rules/ui.md#states), [UI-36](../rules/ui.md#developer-views)).
- One end-to-end run of the local stack with AI, a real draft, and a real judge call, with screenshots of both tabs.

### Observability

The developer endpoints log the operation, the role, the suggestion identifier, and the outcome, with no message text, no draft text ([LOG-29](../rules/logging-and-observability.md#privacy-in-telemetry)). A defect marker increments a counter, because it means a stored row and the contract disagree.

### Security and privacy

- **Authorization.** `backend` checks every call ([UI-40](../rules/ui.md#developer-views), [SEC-16](../rules/security-and-privacy.md#authentication-and-authorization)). Dev mode remains a display preference and grants nothing.
- **Judge and trace.** They describe a ticket that `staff` and `manager` can already read, and they contain scores, stage inputs, and possibly masked text. `admin` cannot read tickets ([ADR-0012](../decisions/0012-roles-v1.md)), so `admin` does not get them.
- **Secrets.** The endpoints never read provider keys, the pseudonym map, or `.env` files.
- **No egress.** Nothing here leaves the deployment; the view only reads data that is already stored.

### Rollout

1. Repair the `ai-service` contract, add examples and the changelog, and regenerate both model sets. This step alone fixes the data-path defect.
2. Add the `backend` contract operations and schemas, with examples; regenerate the `frontend` client.
3. Implement the `backend` use cases and API, then the `frontend` sections.
4. Update [UI-35](../rules/ui.md#developer-views) and the [console UI design](console-ui.md) to describe the new sections, in the same change.
5. Run the tests and the local stack, and attach the evidence.

Rollback: the operations are additive and read-only; removing the routes and the sections restores the previous behavior without a migration.

### Decisions

1. **No text of a rejected draft.** The trace and the evaluation keep the findings of the judge and the lengths of the drafts, never their text, so a rejected draft is never shown, also not in dev mode (ESC-05). Decided on 2026-12-02 by the project lead.
2. **No judge reasoning.** The runtime judge returns no reasoning, so the contract has no reasoning field.
3. **Radix primitives.** The modal is a Radix Dialog and its tabs are Radix Tabs (`@radix-ui/react-tabs`), as [UI-31](../rules/ui.md) requires of interactive widgets. Decided on 2026-12-02 by the project lead.

### Open questions

None.
