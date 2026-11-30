# Design: Developer observability in dev mode

- **Status:** Draft
- **Owner:** SupportIQ maintainers
- **Reviewers:** Contracts gatekeeper, UI maintainers, security reviewer
- **Last reviewed:** 2026-11-30
- **Related:** [UI rules](../rules/ui.md) (UI-35, UI-36, UI-37, UI-40), [security and privacy](../rules/security-and-privacy.md) (SEC-01, SEC-02, SEC-03, SEC-16, SEC-20), [architecture](../rules/architecture.md) (ARCH-03, ARCH-08, ARCH-12, ARCH-21, ARCH-33), [contracts](../rules/contracts.md) (CON-01, CON-08, CON-19, CON-21, CON-22), [ADR-0012](../decisions/0012-roles-v1.md), [runtime LLM-as-a-Judge design](runtime-llm-evaluator.md), [FastText adaptive span masking design](fasttext-adaptive-span-masking.md)

## Summary

Dev mode ([UI-35](../rules/ui.md#developer-views)) replaces the previous inline collapsible developer panel with a large (~90% viewport) 3-tab modal (**Pipeline Trace**, **Adaptive Masking**, **LLM Judge**), backed by `GET /console/tickets/{ticket_id}/suggestions/{suggestion_id}/developer-details` (`getSuggestionDeveloperDetails`). It reuses the existing activation mechanism, role checks (`staff` and `manager` only), and design-system components; it adds no second Developer Mode and no new role. The data comes from real recorded executions (`pipeline_trace`, `adaptive_masking_executions`, `evaluation`), never from synthesized values. Where a stage or historical masking run did not execute, the UI says `NOT EXECUTED` instead of hiding or fabricating it.

## Goals and non-goals

### Goals

- Show, for one suggestion, a unified pipeline trace covering: text normalization, adaptive masking, DistilBERT inference, intent classification, knowledge retrieval, Gemini writer, grounding validation, Gemini judge, critical gates, regeneration, and final decision. Each stage shows its status, duration, inputs, outputs, and error; a stage that did not run shows `NOT EXECUTED`; a failed stage keeps its failure.
- Show the actual per-request adaptive masking execution: FastText version, algorithm/config version, original sanitized vs transformed input, predictive and normalized entropy, masking budget, token-level importance and protection badges, execution status (`EXECUTED`, `SKIPPED`, `FAILED`, `NOT_EXECUTED`, `NOT_CONFIGURED`), and duration.
- Show the actual Gemini LLM-as-a-Judge evaluation: provider, real model ID, timestamp, initial verdict vs final decision, scores, critical gates, issues, unsupported claims, and regeneration attempts.
- Keep every read behind `backend`, with role checks (`staff` and `manager`); never accept an arbitrary file path from a client.
- Change no customer or staff workflow and no production classifier weights.

### Non-goals

- A second developer mode, a new role, a new sign-in path, or a way to act as another account.
- Editing, re-running, or deleting training data, splits, or artifacts from the UI.
- Sending raw judge prompts, provider credentials, or provider request bodies to `frontend`.
- Fabricating historical adaptive masking records for tickets processed before runtime masking was enabled.

## Background

Three pieces of work exist in the working tree, each with its own draft design:

1. `ai-service` emits `evaluation` (`JudgeEvaluation`) and `pipeline_trace` (`PipelineTrace`) inside `DraftOutcome`, and keeps both in the stored result. See [runtime LLM-as-a-Judge design](runtime-llm-evaluator.md) and [release_pipeline.py](../../ai-service/app/suggestions/application/release_pipeline.py).
2. The masking pipeline writes one SQLite file per dataset run, `masking_records.sqlite`, with one row per example, and a `masking_dataset_summary.json` beside it. See [FastText adaptive span masking design](fasttext-adaptive-span-masking.md) and `pipeline/training/export_masking_records.py`. A real run exists at `artifacts/models/fasttext/06-11-2026-00/` with 44 601 rows.
3. Dev mode in `frontend` renders `DeveloperDetailsView` from `SuggestionView` ([console-ui design](console-ui.md), [developer-details.ts](../../frontend/src/features/console-tickets/model/developer-details.ts)).

Two defects in the working tree block the data path and must be fixed before any view can show real data:

- **The `ai-service` contract is malformed.** In `contracts/ai-service.openapi.yaml`, `llm_usage` lost its description and `pipeline_trace` carries a duplicated `description` key. Code generation from it is unreliable until this is repaired.
- **`backend` models are stale and reject the new fields.** `backend/app/suggestions/adapters/generated/__init__.py` has no `JudgeEvaluation` or `PipelineTrace`, and its models use `extra="forbid"`. A real `createDraft` response that carries `evaluation` or `pipeline_trace` therefore fails strict parsing and becomes `AiServiceContractError`; the suggestion part degrades to `unavailable`. The contract examples were not updated either, so contract tests do not catch it.

## Design

### Components and responsibilities

| Component | Responsibility | Change |
|---|---|---|
| `ai-service` | Run adaptive masking before DistilBERT, execute Gemini writer + judge, and emit `evaluation`, `pipeline_trace`, and `adaptive_masking` in `DraftOutcome`. | Runtime adaptive masking + per-stage trace + judge evaluation fields. |
| `backend` | Persist `adaptive_masking_executions` (`r0004_adaptive_masking`), parse `DraftOutcome`, and serve `getSuggestionDeveloperDetails` with `staff`/`manager` role checks. | Migration `r0004`, `PostgresSuggestionStore.load_developer_details`, `GetSuggestionDeveloperDetails`. |
| `frontend` | Render the large 3-tab Developer Details modal (`Pipeline Trace`, `Adaptive Masking`, `LLM Judge`) gated by the existing dev-mode preference. | `DeveloperModal`, `DeveloperDetailsModal`, and tab components. |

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

```mermaid
sequenceDiagram
    participant D as Developer
    participant F as frontend
    participant B as backend
    participant S as masking artifact
    D->>F: open the masking page
    F->>B: listMaskingDatasets
    B->>S: read the configured artifact root, list runs
    B-->>F: dataset runs with summary
    D->>F: choose a run and a filter
    F->>B: listMaskingRecords(dataset, run, partition, cursor)
    B->>S: read-only query with a bounded page
    B-->>F: one page of records
```

### Data and contracts

#### `ai-service` contract

Repair, then bump, following [CON-01](../rules/contracts.md#contract-first-process):

- Restore the `llm_usage` description and remove the duplicated `description` on `pipeline_trace`.
- Add `evaluation` and `pipeline_trace` to the examples of `createDraft` that reach the judge, and one example where the judge did not run.
- Add a changelog entry and update the version table in `contracts/README.md`, which still names 1.3.0 and 1.0.0 while the files say 1.4.0 and 1.1.0.
- Regenerate `ai-service` and `backend` models from the repaired file. This is the fix for the stale-model defect.

#### `backend` contract

New operations, all read-only and all `GET`, in a `/v1/dev/` namespace that exists only for the roles the team approves:

| Operation | Path | Returns |
|---|---|---|
| `getSuggestionDeveloperDetails` | `/v1/console/tickets/{ticket_id}/suggestions/{suggestion_id}/developer-details` | `SuggestionDeveloperDetails`: `pipeline_trace` and `evaluation` |
| `listMaskingDatasets` | `/v1/dev/masking/datasets` | `MaskingDatasetPage`: one entry per dataset run with its summary |
| `listMaskingRecords` | `/v1/dev/masking/datasets/{dataset}/records` | `MaskingRecordPage`: one bounded page, filterable by `partition` and `fold` |

New schemas:

- `SuggestionDeveloperDetails`: `suggestion_id`, `pipeline_trace`, `evaluation`, and a `defect` marker for a stored result that no longer matches the contract.
- `PipelineTrace` and `TraceStage`: `stage_id`, `name`, `status` (`success`, `failed`, `skipped`, `not_executed`), `duration_ms`, `inputs`, `outputs`, `error`. `skipped` renders as `NOT EXECUTED`.
- `JudgeEvaluation` and `JudgeScores`: the fields the judge actually returned, plus `started_at`, `duration_ms`, `regeneration_count`, `final_decision`, and `initial_verdict`. Reasoning is present only when the provider produced it.
- `MaskingRecord`: the columns of `masking_records` that the UI needs, never the whole row; `original_input` and `masked_text` stay Confidential and follow the open question below.
- `MaskingDatasetSummary`: the fields of `masking_dataset_summary.json`.

Every field carries its data class ([SEC-03](../rules/security-and-privacy.md#data-classification)).

#### `backend` storage

No migration. `backend` already stores the exact `ai-service` body in `suggestion_parts.result` ([suggestion_store.py](../../backend/app/suggestions/adapters/suggestion_store.py)). The new use case parses that value with the regenerated strict models and maps it to the contract. A stored result that no longer parses is a defect marker, not a `500`, because old rows may predate the contract.

#### Masking artifacts

The records live in a SQLite file that `pipeline/training` writes. `backend` would read it through a configured artifact root (a setting such as `MASKING_ARTIFACTS_DIR`), with a read-only connection, a bounded page size, and dataset and run names validated against the directory listing, never a client-supplied path. The summary JSON is read from the same run directory.

This crosses [ARCH-03](../rules/architecture.md): components must not share a file-system location, and `backend` does not own `artifacts/`. Two shapes are possible and the choice is an open question:

- **Import.** A `backend` command imports one run into a `backend`-owned table; the API reads its own database. Clean under ARCH-03, at the cost of a migration and an import step.
- **Read-only artifact mount.** `backend` reads the run directory as a versioned artifact, as `ai-service` reads model artifacts. Cheaper, but it needs an explicit ARCH-03 exception in an ADR.

### Errors and guardrails

| Failure | Behavior | Test |
|---|---|---|
| The role may not read the ticket or the masking data | `403`, no data in the body | Integration test per role |
| The suggestion is not the current one, or does not exist | `404` | Integration test |
| The stored result no longer matches the contract | `200` with `defect`, empty trace and evaluation | Unit test with an old row |
| A stage did not run | `status: skipped`, shown as `NOT EXECUTED` | Unit test per stage |
| A stage failed | `status: failed` with the recorded error; later stages stay visible | Unit test |
| The judge returned no reasoning | The reasoning field is absent, never an empty string | Contract test |
| The artifact root is not configured or the run is missing | `listMaskingDatasets` returns an empty page; records of a missing run return `404` | Integration test |
| A client sends a path-like dataset name | `422`; only names from the directory listing are accepted | Unit test |
| The database is slow or the file is locked | Bounded timeout, `503` with a retryable problem type | Integration test with a locked file |

The view is read-only throughout: it never sends a reply, approves a refund, changes an order, or edits a split or an artifact ([FR-04, FR-06](../product/requirements.md), [DATA-23](../rules/data-and-ml.md#splits-and-evaluation-protocol), [DATA-25](../rules/data-and-ml.md#leakage)).

### Alternatives considered

1. **Put the new fields on `SuggestionView`.** Rejected: every staff and manager request would carry judge reasoning and a full trace, whether or not dev mode is on. A lazy developer endpoint keeps the normal payload unchanged and keeps the extra data behind one explicit request.
2. **A separate Developer area in the console.** Rejected for the suggestion data: it would duplicate the ticket context and the existing panel. Only the masking data, which is not ticket-scoped, needs its own page.
3. **Read the masking SQLite from `frontend`.** Rejected: the browser cannot read repository files, and it would bypass role checks.
4. **Re-run masking from the UI.** Rejected: training-time only, and it would let a screen change data.

### Testing and evaluation

- Unit tests for the mapping of `JudgeEvaluation`, `PipelineTrace`, and `MaskingRecord`, including absent fields, `skipped` stages, failed stages, and a stored result from before the contract change.
- Contract tests that parse every updated `createDraft` example through the `backend` models; this is the regression test for the stale-model defect.
- Integration tests per role for each new operation, including `403`, `404`, `422`, and the empty artifact root.
- Frontend unit tests for the three sections, with a story for each state (loading, empty, error, partial, permission denied) ([UI-23](../rules/ui.md#states), [UI-36](../rules/ui.md#developer-views)).
- One end-to-end run of the local stack with AI, a real draft, and a real judge call, with screenshots of the three sections. The masking page is checked against the existing `06-11-2026-00` run.

### Observability

The developer endpoints log the operation, the role, the suggestion or dataset identifier, and the outcome, with no message text, no draft text, and no masking text ([LOG-29](../rules/logging-and-observability.md#privacy-in-telemetry)). A defect marker increments a counter, because it means a stored row and the contract disagree.

### Security and privacy

- **Authorization.** `backend` checks every call ([UI-40](../rules/ui.md#developer-views), [SEC-16](../rules/security-and-privacy.md#authentication-and-authorization)). Dev mode remains a display preference and grants nothing.
- **Judge and trace.** They describe a ticket that `staff` and `manager` can already read, and they contain scores, stage inputs, and possibly masked text. `admin` cannot read tickets ([ADR-0012](../decisions/0012-roles-v1.md)), so `admin` does not get them.
- **Masking records.** `original_input` is a simulated customer message from Bitext, so [SEC-02](../rules/security-and-privacy.md#data-classification) classifies it as Confidential. [SEC-01](../rules/security-and-privacy.md#data-classification) allows Confidential data only to roles that need it, and [UI-35](../rules/ui.md#developer-views) forbids dev mode from showing data a role cannot already see. No console role currently needs training text. **This is the main open question.**
- **Secrets.** The endpoints never read provider keys, the pseudonym map, or `.env` files.
- **No egress.** Nothing here leaves the deployment; the view only reads data that is already stored.

### Rollout

1. Repair the `ai-service` contract, add examples and the changelog, and regenerate both model sets. This step alone fixes the data-path defect.
2. Add the `backend` contract operations and schemas, with examples; regenerate the `frontend` client.
3. Implement the `backend` use cases and API, then the `frontend` sections, then the masking page.
4. Update [UI-35](../rules/ui.md#developer-views) and the [console UI design](console-ui.md) to describe the new sections, in the same change.
5. Run the tests and the local stack, and attach the evidence.

Rollback: the operations are additive and read-only; removing the routes and the sections restores the previous behavior without a migration.

### Open questions

1. **Who may see raw masking records?** [SEC-01](../rules/security-and-privacy.md#data-classification) and [UI-35](../rules/ui.md#developer-views) do not allow `staff`, `manager`, or `admin` to see Bitext training text, and `admin` cannot read ticket data either. The team must choose: show only aggregate statistics to console roles and keep the raw record browser in a local-only developer tool; add a rule change that allows raw records where dev mode is on in a local build; or introduce an explicit, default-off setting that names who may see them. Until this is decided, only the summary is safe to show.
2. **Where do the masking records live for `backend`?** Import them into a `backend` table ([ARCH-03](../rules/architecture.md) clean), or read the run directory as a versioned artifact under a new ADR exception?
3. **Does the judge reasoning belong in the panel?** It is Confidential and may quote the masked customer message. The team must confirm that `staff` and `manager` may see it, or that it is shown only in a local build.
