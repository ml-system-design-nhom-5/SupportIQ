# Design: Deferred runtime judge

- **Status:** Approved
- **Owner:** project lead
- **Reviewers:** ML engineer, backend engineer, frontend engineer, contracts gatekeeper, and a second reviewer for [SEC-35](../rules/security-and-privacy.md#security-review)
- **Last reviewed:** 2026-12-04
- **Related:** [ADR-0045](../decisions/0045-deferred-runtime-judge.md), [runtime LLM evaluator design](runtime-llm-evaluator.md), [judge alignment design](judge-alignment-and-honest-outcomes.md), [backend ticket workflow design](backend-ticket-workflow.md), [console UI design](console-ui.md), [ADR-0022](../decisions/0022-server-sent-events-for-suggestion-progress.md), [ADR-0024](../decisions/0024-event-schema-of-the-suggestion-progress-stream.md), [ADR-0044](../decisions/0044-a-gemini-api-key-of-its-own-for-the-runtime-judge.md), FR-03, FR-04, FR-06, NFR-07

## Summary

Today `ai-service` judges every draft inside `createDraft`, within the one LLM budget of 10 s (NFR-07). When the draft takes most of that budget, the judge has no time left, fails closed, and the draft is discarded as `llm_unavailable`; staff then write the reply from scratch. On 2026-12-04, a draft that took about 9.35 s left the judge 0.65 s, and staff lost it. This design keeps such a draft: `ai-service` returns it with a pending judgment, a `backend` worker asks `ai-service` to judge it afterwards, and the console shows the draft at once with the tag "AI judge is checking this draft". Staff can send it or submit it for approval before the verdict arrives, but only after they confirm a warning in a pop-up dialog that the AI judge has not checked the draft yet. A verdict other than `pass` keeps the draft visible with a warning that staff must acknowledge before they send it; a verdict that arrives after the draft was sent is stored and marked for review.

## Goals and non-goals

### Goals

- A draft that passed `check_placeholders` and `check_grounding`, but whose judge could not run or finish within the budget, reaches staff instead of being discarded.
- A draft whose judgment is pending is sent or submitted for approval only after staff confirm, in a pop-up dialog, that the AI judge has not checked it yet. `backend` enforces the confirmation through the warning `judge_pending`, which `acknowledged_warning_ids` must name.
- The deferred judgment uses the same judge instructions, model, key ([ADR-0044](../decisions/0044-a-gemini-api-key-of-its-own-for-the-runtime-judge.md)), critical gates, release, and policy sources as the judge inside `createDraft`.
- The verdict reaches an open console through the suggestion progress stream, without a reload.
- A `flag`, `fail`, or `insufficient` verdict, or a deferred judgment that finally fails, keeps the draft visible with a warning. Staff send it only after they acknowledge that warning, through the existing `acknowledged_warning_ids` of `sendReply` and `createReplyProposal`.
- The judge inside `createDraft` stays as it is when it finishes in time: a draft judged in time is returned exactly as today.

### Non-goals

- A regeneration after a deferred `fail`. Staff already see the draft; a new draft would replace text they may be reading.
- A change of the judge instructions, the model, the critical gates, or NFR-07.
- A change of the authority rule: a ticket that requires authority still needs a manager (FR-06, SEC-18).
- Blocking selection or copy of the draft text. Staff may send the draft itself after the confirmation, so a copy block would protect nothing.

## Background

- The judge runs after the deterministic checks and before the draft is returned. A technical failure of the judge, its timeout included, ends the draft as `NoDraft(llm_unavailable)` ([runtime LLM evaluator design, Goals](runtime-llm-evaluator.md#goals)).
- `backend` stores each suggestion part once: the trigger `suggestion_parts_final_parts_stay_final` refuses any update of a part that is no longer `pending` ([`r0003_ticket_workflow.py`](../../backend/app/migrations/versions/r0003_ticket_workflow.py)). A later verdict therefore needs a place of its own.
- `sendReply` and `createReplyProposal` already refuse with `409 suggestion-pending` while a part is pending, and require `acknowledged_warning_ids` to name every warning of the analysis part ([`tickets/domain/console.py`](../../backend/app/tickets/domain/console.py), [`tickets/domain/replies.py`](../../backend/app/tickets/domain/replies.py)).
- The suggestion progress stream (`getSuggestionEvents`) ends once no part is pending, and its event carries only the two part statuses ([ADR-0024](../decisions/0024-event-schema-of-the-suggestion-progress-stream.md)).
- `ai-service` keeps no state between requests and scales to zero on Modal ([ADR-0018](../decisions/0018-hosting-of-ai-service-on-modal.md)), so a background task inside `ai-service` could be lost; `backend` already has a job queue with leases and attempts ([backend ticket workflow design](backend-ticket-workflow.md)).
- A draft citation carries the KB document ID, its version, and the cited snippet ([`KbDocumentCitation.yaml`](../../contracts/schemas/KbDocumentCitation.yaml)).

## Design

### Components and responsibilities

| Component | Responsibility |
|---|---|
| `ai-service`, `createDraft` | Unchanged while the judge finishes. When the judge cannot start (less budget left than `JUDGE_ATTEMPT_TIMEOUT_MS`) or fails technically (timeout, provider error, invalid output), it returns `draft_ready` with `judgment_status: pending`, without a verdict, instead of `NoDraft(llm_unavailable)`. Only the first draft is deferred; a regenerated draft whose judge fails still fails closed, because its first version already failed. The setting `JUDGE_DEFERRAL_ENABLED`, `false` by default, turns this on. |
| `ai-service`, `createDraftJudgment` (new) | `POST /v1/draft-judgments`. Judges one draft and returns the verdict. It refuses a request for another release than the one it serves (`422 invalid-request`). It rebuilds the policy sources with the same retrieval as `createDraft` for the same release, `as_of`, message, and intent, and checks that every cited KB version is among them. It masks the text (SEC-06), calls the judge once with its own timeout `JUDGE_DEFERRED_TIMEOUT_MS` (8 000 by default), and applies the critical gates. It never regenerates. A technical failure answers `503 not-ready`. |
| `backend`, job runner | When a draft arrives with `judgment_status: pending`, it stores the draft part as `draft_ready`, as today, and in the same transaction inserts a draft judgment `pending` and its job `queued`. |
| `backend`, judgment worker | A second kind of job in the existing claim loop, with the same lease and attempts (`suggestion_job_lease_ms`, `suggestion_job_max_attempts`). It sends `createDraftJudgment` with the stored pseudonymized request, the draft, the order context, and the release ID. It stores the verdict once. After the last attempt, or on `422 invalid-request`, the judgment ends `unavailable`. |
| `backend`, console operations | A pending judgment adds the warning `judge_pending` to the warnings of the suggestion, so `sendReply` and `createReplyProposal` refuse with `422` unless `acknowledged_warning_ids` names it, as for every other warning. When the verdict arrives, `judge_pending` is replaced by the warning of the verdict, if any. A reply or proposal sent while the judgment was pending records that fact; a later verdict other than `pass` marks it for review. The progress stream stays open while a judgment is pending, and its event carries `judgment_status`. |
| `frontend`, console | Shows the draft with the tag "AI judge is checking this draft". Send and Submit for approval stay enabled; while the judgment is pending, each opens a pop-up dialog: "The AI judge has not checked this draft yet. Read the claims and their sources before you send it." Confirming acknowledges `judge_pending`; cancelling sends nothing. After the verdict, the console shows its warning in the existing warning list with its acknowledgement checkbox. |
| `backend` and `frontend`, developer details | `getSuggestionDeveloperDetails` relays the evaluation of the deferred judgment once its verdict is final, because the stored draft result has none. In dev mode, the draft details of the sidebar show the status of the judgment, and the LLM Judge tab says "Judgment pending" until the verdict arrives, then loads the evaluation again (UI-35). |

### Flow

```mermaid
sequenceDiagram
    participant W as backend job runner
    participant A as ai-service
    participant J as backend judgment worker
    participant C as console

    W->>A: createDraft
    alt judge finishes within the budget
        A-->>W: draft_ready (judged) or NoDraft, as today
    else judge cannot start, times out, or fails technically, deferral on
        A-->>W: draft_ready, judgment_status pending
        W->>W: store draft part draft_ready + judgment pending + job queued
        W-->>C: progress event: draft_status draft_ready, judgment_status pending
        C->>C: show draft, tag "AI judge is checking"
        opt staff send or propose before the verdict
            C->>C: pop-up warning; confirm acknowledges judge_pending
            C->>W: sendReply / createReplyProposal (judge_pending acknowledged)
            W->>W: reply stored, marked "sent before the verdict"
        end
        J->>A: createDraftJudgment (release ID, pseudonymized request, draft)
        alt verdict
            A-->>J: pass / flag / fail / insufficient
            J->>J: store verdict once
            J-->>C: progress event: judgment_status = verdict
            alt pass
                C->>C: tag removed, no warning
            else flag, fail, or insufficient, draft not sent yet
                C->>C: warning to acknowledge before Send
            else flag, fail, or insufficient, draft already sent
                J->>J: reply marked for review
            end
        else 503 not-ready or timeout
            J->>J: retry within suggestion_job_max_attempts
            J-->>C: after the last attempt: judgment_status unavailable
            C->>C: warning "not checked" to acknowledge
        else 422 invalid-request (release mismatch, unmappable citation)
            J-->>C: judgment_status unavailable at once
        end
    else judge fails technically, deferral off
        A-->>W: NoDraft(llm_unavailable), as today
    end
    Note over C: staff send only with every warning acknowledged; a ticket that requires authority still needs a manager
```

A newer suggestion for the same ticket cancels the pending judgment of the older one, as it cancels its pending parts today. A judgment that ends after its suggestion is no longer current is stored but changes nothing in the console.

### Data and contracts

The contract changes go first, in their own PR, through the [contract-first process](../rules/contracts.md#contract-first-process). Every change is additive.

**`ai-service.openapi.yaml`, 1.2.0**

- `DraftReadyOutcome.judgment_status`: optional, `completed | pending`. Absent means `completed`, so a consumer of 1.1.0 keeps working. With `pending`, `evaluation` is absent.
- `createDraftJudgment`, `POST /v1/draft-judgments`, service token required. Request `DraftJudgmentRequest`: `release_id`, `as_of`, `message` (pseudonymized), `intent`, `is_authority_required`, `is_clarification`, `order_context` (the allow-list of SEC-05), and `draft` (`JudgedDraft`, a `Draft` closed for a request body, CON-07). Response `DraftJudgment`: `verdict` (`JudgeVerdict`), `reason_codes`, `staff_note`, `evaluation` (`JudgeEvaluation`), `llm_usage`. Problems use existing problem types: `422 invalid-request` for a release mismatch or a citation that the rebuilt sources do not hold, both never retried, and `503 not-ready` for a technical failure of the judge, retried. `backend` waits at most `ai_service_judgment_timeout_ms` (10 000 by default).

**`backend.openapi.yaml`, 1.7.0**

- `ReadyDraftPart.judgment` (`DraftJudgmentView`): optional object with `status` (`DraftJudgmentStatus`: `pending | pass | flag | fail | insufficient | unavailable`), the `warning` to acknowledge for every status except `pass`, the verdict's `staff_note`, and `completed_at`. Absent means the draft was judged inside `createDraft`. Each status has its own warning ID (`judgment-pending`, `judgment-flag`, `judgment-fail`, `judgment-insufficient`, `judgment-unavailable`), so an acknowledgement of the pending warning never covers a verdict that arrived since: a send in that race gets `422`. A draft judged in time whose judge says `flag` carries `judge_flagged` only in the analysis that the `createDraft` response embeds; when the analysis part came from `createAnalysis`, `backend` adds the warning `judgment-flag` to the warnings of the analysis part, so staff acknowledge the flag whichever call stored the analysis part.
- `SuggestionProgressEvent.judgment_status`: optional, the same values. The stream stays open while it is `pending` ([ADR-0024](../decisions/0024-event-schema-of-the-suggestion-progress-stream.md) is extended by ADR-0045).
- `AiReasonCode`: new value `judge_pending`, the warning of a pending judgment, which `acknowledged_warning_ids` must name for `sendReply` and `createReplyProposal`; and new value `judge_unavailable`, the warning of a deferred judgment that finally failed.
- The reply and the reply proposal views gain `draft_judgment` (`SentDraftJudgment`): `status`, `is_sent_before_verdict`, and `is_review_needed`, so a reply sent before a non-`pass` verdict can be found and reviewed. `fail` adds `judge_rejected`, `flag` adds `judge_flagged`, and `insufficient` adds `missing_information`.

**`backend` database, migration `r0005`**

| Table `draft_judgments` | |
|---|---|
| `suggestion_id` | Primary key, references the draft part of the suggestion |
| `status` | `pending, pass, flag, fail, insufficient, unavailable, cancelled`; final values never change (a trigger, as for the parts) |
| `reason_codes`, `staff_note`, `evaluation`, `llm_usage` | The verdict as `createDraftJudgment` returned it |
| `job_state`, `attempt_number`, `lease_expires_at` | The job of the worker, with the columns and the claimable index of `suggestion_jobs` |
| `created_at`, `completed_at` | Times of the deferral and of the verdict |
| `sent_before_verdict_at` | When staff sent or proposed the draft while the judgment was pending, else null |

### Errors and guardrails

| Failure | Behavior | Test |
|---|---|---|
| Judge cannot start or fails technically inside `createDraft`, deferral on | `draft_ready` with `judgment_status: pending`; the draft passed both deterministic checks | ai-service unit tests for each failure |
| The same, deferral off | `NoDraft(llm_unavailable)`, as today | ai-service unit test |
| The regenerated draft's judge fails | `NoDraft`, as today: never deferred | ai-service unit test |
| Staff send or propose while the judgment is pending, without acknowledging `judge_pending` | `422`, as for any warning that is not acknowledged; nothing is stored | backend integration test |
| Staff confirm the pop-up and send while the judgment is pending | The reply is sent and marked "sent before the verdict" | backend integration test, frontend flow test |
| A verdict other than `pass` arrives after the draft was sent | The verdict is stored; the reply is marked for review | backend integration test |
| `createDraftJudgment` answers `503 not-ready` or times out | Retry within the job attempts; then `unavailable` with the warning `judge_unavailable` | backend unit test with a fake client |
| `ai-service` serves another release | `422 invalid-request`; the judgment ends `unavailable` at once | contract test and backend unit test |
| A cited version is missing from the rebuilt sources | `422 invalid-request`; the judgment ends `unavailable` | ai-service unit test |
| Verdict `flag`, `fail`, or `insufficient` | Draft stays visible; Send requires acknowledging the added warning | backend integration test, frontend flow test |
| A newer suggestion starts while a judgment is pending | The judgment becomes `cancelled`; its job stops | backend integration test |
| Staff cancel the pop-up | Nothing is sent | frontend unit test |

Guardrails:

- **Staff action (guardrail 1, FR-04):** nothing is sent without a staff action and an explicit confirmation; the deferral never sends automatically.
- **Evidence (guardrail 2, FR-03):** a deferred draft has passed `check_placeholders` and `check_grounding`, so every policy claim is cited. A draft without evidence still abstains.
- **Authority (FR-06):** `403 authority-required` for staff on a ticket that requires authority does not change.
- **Judge as a safeguard (guardrail 5):** with this design, staff can send a draft that the judge has not checked yet, after confirming the pop-up, and a draft whose judge says `fail`, after acknowledging the warning. Today neither reaches them. ADR-0045 records these choices of the requester for the team to accept or reject ([Open questions](#open-questions)).

## Alternatives considered

- **Keep the judge synchronous only (today).** Simple and fully fail closed, but a slow draft is lost even when it passed both deterministic checks.
- **Keep the judge's 2.5 s out of every draft attempt.** Implemented on 2026-12-04 and withdrawn the same day at the requester's decision: it protects the judge's time but loses drafts that finish after 7.5 s.
- **Return the draft with a "not judged" tag and never judge it.** Rejected: no judge verdict would ever exist for the draft, not even for review after it was sent.
- **Block send, proposal, and copy until the verdict.** The first version of this design, on 2026-12-04. Safer: no draft is sent unchecked. Changed the same day at the requester's decision, so that staff are not kept waiting; it stays the fallback if the team rejects sending before the verdict.
- **Judge in the background inside `ai-service`.** Rejected: `ai-service` holds no state and scales to zero on Modal, so a background task could be lost, and nothing would retry it.
- **Keep a `fail` draft read-only.** Safer: staff read it but cannot send it, as close to today's behavior as a visible draft gets. Not chosen by the requester; it stays the fallback if the team rejects sending after `fail`.
- **Judge only the cited snippets.** Simpler than rebuilding the sources, but the judge would see fewer passages than inside `createDraft`, so its verdicts would differ from the measured ones.

## Testing and evaluation

- **Unit:** the deferral decision in `ai-service`; `createDraftJudgment` with each verdict and each failure; the worker's claim, retry, and final `unavailable`; the console's blocks and the warning that each verdict adds.
- **Contract:** the examples of both contracts validate, and the Prism mocks answer `createDraftJudgment` and the new fields (`pnpm run check`, `pnpm run check:mock`).
- **Integration:** a send and a proposal during a pending judgment get `422` without acknowledging `judge_pending`, and succeed with it, marked "sent before the verdict"; after `fail`, a send without acknowledgement gets `422`, and with it succeeds; a `fail` verdict after the send marks the reply for review.
- **Flow (frontend):** the tag, the pop-up and its cancel, and the update after the verdict.
- **Measure** on the shared scenario set, before and after, on the same release: the share of drafts deferred, the time from deferral to verdict (p50, p95), the verdict distribution of deferred drafts against judged-in-time drafts, the share of drafts sent before their verdict, and among them the share whose verdict was not `pass`, and the share of `fail` drafts that staff send after acknowledging.

## Observability

- `ai-service` event `draft.judge_deferred`, at `info`, with the reason (`budget_left`, `llm_unavailable`, `llm_invalid_output`) and `judge_ms`; event `draft.judgment_completed` for `createDraftJudgment`, with `judge_status`, `judge_ms`, and the scores in basis points, as `draft.judged` has them.
- `backend` events `judgment.queued`, `judgment.completed` (with `status` and `wait_ms` from deferral to verdict), and `judgment.unavailable` (with the cause), each with the suggestion ID and the trace ID.
- Metrics: deferred drafts, judgment wait time, verdicts by status, sends before the verdict, sends before a verdict that was not `pass`, and sends after a non-`pass` verdict.
- No event holds a message, a draft, a snippet, or a staff note (LOG-29).

## Security and privacy

- `createDraftJudgment` receives the same pseudonymized message and allow-listed order context as `createDraft`, and nothing else; `backend` reuses the stored pseudonymized request and never sends restored text (SEC-36). `ai-service` masks again before the LLM call (SEC-06).
- The operation requires the service token, like every operation of `ai-service` except the health checks.
- The judge uses its own Gemini key ([ADR-0044](../decisions/0044-a-gemini-api-key-of-its-own-for-the-runtime-judge.md)); no new external service.
- `evaluation` and `staff_note` are stored as the draft part stores them today, with the same data class.

## Rollout

1. Contract PR: both contracts, examples, mocks, and changelogs.
2. `ai-service`: `createDraftJudgment`, and the deferral behind `JUDGE_DEFERRAL_ENABLED=false`. A new release passes the offline evaluation gate (ARCH-40).
3. `backend`: migration `r0005`, the worker, the console checks, and the progress stream.
4. `frontend`: the tag, the pop-up, and the warnings.
5. Turn on `JUDGE_DEFERRAL_ENABLED` in the local run, then on Modal.

Rollback: set `JUDGE_DEFERRAL_ENABLED=false`. `ai-service` returns to fail closed; judgments already pending finish or end `unavailable`, and the table stays.

## Open questions

- **Sending before the verdict (guardrail 5).** The requester chose to let staff send a draft that the judge has not checked yet, after a pop-up confirmation. The team decides in ADR-0045 whether this weakens a safeguard; if it does, send and proposal stay blocked until the verdict (the first version of this design).
- **Sending after `fail` (guardrail 5).** The requester chose to let staff send a draft whose judge says `fail`, after acknowledging the warning. The team decides the same way; if it weakens a safeguard, a `fail` draft stays read-only.
- **Review of a reply sent before a `fail` verdict.** Who reviews it, and is the customer contacted again? This design only marks the reply.
- **A judgment that finally fails.** This design treats it like `fail`: visible, sendable after acknowledgement. The team may prefer read-only.
- **NFR-07.** The deferred judgment runs after the 10 s of the draft. The team confirms that NFR-07 covers the time until staff see a draft, not the time until its judgment.
- **Tickets that require authority.** Should their drafts be deferred at all, or always fail closed as today?
- **The longest wait.** With 3 attempts of 8 s and the lease, a judgment can take about a minute before it ends `unavailable`. Is that acceptable to staff?
