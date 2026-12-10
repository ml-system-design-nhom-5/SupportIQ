# Changelog

All notable changes to the contracts in this folder. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and each contract is versioned with [Semantic Versioning](https://semver.org/spec/v2.0.0.html) in its `info.version` (CON-24).

## `backend.openapi.yaml`

### [1.8.0] - 2026-12-10

Adds the search and the filters of the console inbox and the order of each ticket in a queue, from the [inbox search and filters design](../docs/design/inbox-search-and-filters.md). The change is compatible (CON-19): three new optional query parameters and a new optional field in a response.

#### Added

- `q` on `listConsoleTickets`: lists only the tickets whose ticket ID or order ID equals it, or whose customer's display name contains it, ignoring case and accents. Confidential: never logged and never in a cursor.
- `intent` on `listConsoleTickets`, repeatable: lists only the tickets whose current intent is one of the values.
- `escalation_reason` on `listConsoleTickets`, repeatable: lists only the tickets with an escalation that has one of the staff reason codes.
- `order_id` in `TicketSummary`, absent for an imported ticket without an order.
- The examples `listConsoleTickets/search-by-order.json`, `listConsoleTickets/filtered-by-intent.json`, `problems/invalid-search.json`, and `problems/invalid-filter.json`; `order_id` in the other examples of `listConsoleTickets`.

#### Changed

- `InvalidConsoleListRequest` and the description of `Cursor` cover the new parameters: a cursor sent with other `intent` or `escalation_reason` values returns `422`, and with another `q` the page holds the matching tickets after its position.
- `info.description` names version 1.8.0.

### [1.7.0] - 2026-12-04

Adds the deferred judgment of a draft of [ADR-0045](../docs/decisions/0045-deferred-runtime-judge.md) and the [deferred runtime judge design](../docs/design/deferred-runtime-judge.md). The change is compatible (CON-19): new optional response fields and new enum values in responses, which consumers map to an unspecified reason (CON-22).

#### Added

- `judgment` in `ReadyDraftPart`, with the schemas `DraftJudgmentView` and `DraftJudgmentStatus`: the status of a deferred judgment, the warning to acknowledge for every status except `pass`, the staff note of the verdict, and when the judgment ended.
- `judgment_status` in `SuggestionProgressEvent`. The suggestion progress stream stays open while a judgment is `pending`.
- `judge_pending` and `judge_unavailable` in `AiReasonCode`, set only by `backend`.
- `draft_judgment` in `ConsoleReplyView` and `ReplyProposalView`, with the schema `SentDraftJudgment`: whether the draft was sent or proposed before its verdict, and whether it needs review.
- The examples `getConsoleTicket/judgment-pending.json`, `getConsoleTicket/judgment-failed.json`, `getSuggestionEvents/judgment-pending.json`, and `getSuggestionDeveloperDetails/judged-later.json`.

#### Changed

- `sendReply` and `createReplyProposal`: `acknowledged_warning_ids` names the warning of the judgment too; a `pending` judgment is no `pending` part.
- `SuggestionDeveloperDetails.evaluation`: for a draft whose judgment was deferred, the evaluation of that judgment once its verdict is final.
- `info.description` names version 1.7.0.

### [1.6.0] - 2026-12-02

Adds the star ratings of support replies of [ADR-0041](../docs/decisions/0041-star-ratings-of-support-replies.md) and the [reply ratings design](../docs/design/reply-ratings.md). The change is compatible (CON-19): one new operation, a new optional field in a response, and a new field in the report.

#### Added

- `createShopTicketRating` (`POST /v1/shop/tickets/{ticket_id}/rating`), for `customer`, with `Idempotency-Key`: rates the reply of one of the caller's tickets with 1 to 5 stars, once. `409 invalid-ticket-state` when the reply was not sent yet or the ticket was rated already.
- `CreateShopTicketRatingRequest`, `RatingStars`, `ShopTicketRating`, `StarRatingCount`, and the response `RatingConflict`.
- `rating` in `ShopTicketView`, present once the customer rated the reply.
- `reply_ratings` in `ConsoleReport`: the count, the average, and the count per star value of the ratings in the period.
- The examples `createShopTicketRating/rated.json` and `problems/ticket-not-ratable.json`; `reply_ratings` in both examples of `getConsoleReport`.

#### Changed

- `info.description` names version 1.6.0 and lists reply ratings among the writes.

### [1.5.0] - 2026-12-02

Adds the runtime judge of the [judge alignment design](../docs/design/judge-alignment-and-honest-outcomes.md) and the developer details of the [developer observability design](../docs/design/developer-observability.md). The change is compatible (CON-19): new enum values in responses, which consumers map to an unspecified reason (CON-22), new schemas, and one new operation.

#### Added

- `judge_rejected` in `AiReasonCode`: the runtime judge rejected the draft after its one regeneration, although the draft passed the grounding check.
- `judge_flagged` in `AiReasonCode`: a warning only; the runtime judge flagged the draft for staff attention.
- `getSuggestionDeveloperDetails` (`GET /v1/console/tickets/{ticket_id}/suggestions/{suggestion_id}/developer-details`), for `staff` and `manager`, with the schema `SuggestionDeveloperDetails` and the examples `getSuggestionDeveloperDetails/ready.json` and `getSuggestionDeveloperDetails/regenerated.json`.
- The schemas `JudgeEvaluation`, `JudgeScores`, `JudgeVerdict`, `JudgeCriterion`, `RegenerationAttempt`, `PipelineTrace`, `TraceStage`, `TraceStageStatus`, and `TraceValue`. Their enum values are `lower_snake_case` (CON-18), and an absent field replaces `null` (CON-08). A `RegenerationAttempt` holds the length of a rejected draft, never its text (ESC-05).

### [1.4.0] - 2026-11-29

Adds `HEAD` on the readiness check of [ADR-0034](../docs/decisions/0034-head-requests-on-the-readiness-check.md), because the keep-alive monitor of the demo sends only `HEAD` and got `405`, so it never ran the database check. The change is compatible (CON-19): one new operation. `/health/live` stays `GET` only.

#### Added

- `checkReadinessHead` (`HEAD /health/ready`), without a session: the check of `checkReadiness` with the same statuses, `204`, `500`, and `503`, and no body (RFC 9110, section 9.3.2). It has no example, because none of its responses has a body.

#### Changed

- `info.description` names version 1.4.0.

### [1.3.0] - 2026-11-16

Adds the suggestion progress stream of [ADR-0022](../docs/decisions/0022-server-sent-events-for-suggestion-progress.md), so the console no longer polls the workspace while a suggestion part is `pending`. The change is compatible (CON-19): one new operation. Prism does not mock `text/event-stream`, so `frontend` tests the stream with a fake `EventSource` and the mock exercises the fallback (ADR-0022, statement 9).

#### Added

- `getSuggestionEvents` (`GET /v1/console/tickets/{ticket_id}/suggestion-events`), for `staff` and `manager`: `text/event-stream` with `retry: 3000`, the current state, and one `suggestion` event per change, whose `data` is a `SuggestionProgressEvent`; a `: ping` comment after 15 s without an event; `204` for a ticket that is not `open`, is in `manual` mode, or has no `pending` part.
- `SuggestionProgressEvent`, with only `suggestion_id`, `analysis_status`, and `draft_status`. The schema of the `200` response describes one event, `event` and `data`, and gives `data` this schema with `contentSchema` ([ADR-0024](../docs/decisions/0024-event-schema-of-the-suggestion-progress-stream.md)), so the contract tests check every event.
- The example `getSuggestionEvents/draft-ready.json`, one event.

#### Changed

- The descriptions of `getConsoleTicket`, `createSuggestion`, `PendingAnalysisPart`, and the timeouts of `info.description` name the stream instead of the poll.
- `info.description` names version 1.3.0.

### [1.2.1] - 2026-11-15

Clarifies two descriptions of the report, as the project lead decided on 2026-11-14 for the report of the [backend ticket workflow design](../docs/design/backend-ticket-workflow.md#reports). The change is compatible (CON-19): no schema, operation, or example changes.

#### Changed

- `ConsoleReport.end_to_end_latency`: a ticket whose first draft part was `cancelled`, for example by an intent correction, is left out, because staff got no result from it; a first draft that ended `unavailable` or `llm_unavailable` still counts. Before, the description did not say how a cancelled first draft counts.
- `ModeHandlingTime.ticket_count`: a ticket counts only when its first view came no later than its reply. A ticket first viewed after its reply, for example when the view failed while the reply was sent, is left out, because its handling time would be negative. Before, the description counted every closed ticket that had a first view.
- `info.description` names version 1.2.1.

### [1.2.0] - 2026-11-12

Adds the review console of staff and managers and the versions page of the admin area, the operations that the project lead approved on 2026-11-12 from the [contracts v1 design](../docs/design/contracts-v1.md#rollout), as the [backend ticket workflow design](../docs/design/backend-ticket-workflow.md) implements them. Every change is compatible (CON-19): new operations, new schemas, and new problem types in responses. Consumers regenerate their code and map the new problem types to a safe default (CON-22). The provider tests of `backend` run over every operation, so they pass again only with the implementation of these operations (CON-01, step 5).

#### Added

- `listConsoleTickets` (`GET /v1/console/tickets`), for `staff` (`open` only) and `manager`: one queue per `status`, waiting tickets oldest first and closed tickets newest first by `closed_at`, which each closed item carries, with a message excerpt of at most 160 characters.
- `getConsoleTicket` (`GET /v1/console/tickets/{ticket_id}`): the ticket workspace with the order, the customer's other orders, the current suggestion with pseudonyms restored, the proposal, the escalation, the reply, and `allowed_actions`.
- `recordTicketView` (`POST /v1/console/tickets/{ticket_id}/views`), in every ticket state: starts the handling clock, and starts a `kb_version_changed` or `retry` suggestion on an `open` ticket in `assisted` mode when the rules of the contracts v1 design call for one. When `ai-service` does not answer the KB version read in time, the view is still recorded and no `kb_version_changed` suggestion starts.
- `createSuggestion` (`POST /v1/console/tickets/{ticket_id}/suggestions`): an intent correction (ESC-01) or a retry, answered with `202` and a pending suggestion. A retry repeats the input of the failed suggestion, including the intent that staff chose, as the project lead decided on 2026-11-12. A ticket in `manual` mode gets `409 invalid-ticket-state`.
- `createReplyProposal`, `sendReply`, and `createEscalation`, with request bodies discriminated by `basis`. `sendReply` is the only operation that sends anything to a customer, and staff get `403 authority-required` on a ticket that requires authority, also while a suggestion part is pending (FR-04, FR-06). A proposal's basis is `ReplyProposalBasis`, without `reply_proposal`. `createEscalation` has its own `422` response, `InvalidEscalation`, for a missing note with `other`; the `422` of `sendReply` and `createReplyProposal` lists the same example, `note-required`.
- `getConsoleKbDocumentVersion` (`GET /v1/console/kb-documents/{document_id}/versions/{version}`): the full KB document version, read from `ai-service`, as the shared schema `KbDocumentVersion`. The contracts v1 design named it `getKbDocumentVersion`; the new name keeps its example folder apart from that of the `ai-service` contract.
- `getConsoleReport` (`GET /v1/console/reports`), for `manager`: the figures of FR-10 and the handling time of NFR-11 for a period. The draft decisions break down edits and rejections by staff reason code (`edit_by_reason`, `reject_by_reason`, ADR-0006), as the project lead decided on 2026-11-12; the breakdown by intent stays out of the report, in the decision-record export and on the Staff outcomes dashboard (LOG-27).
- `getAdminVersions` (`GET /v1/admin/versions`), for `admin`: the build version of `backend` and the versions that `ai-service` serves, with `ai_service_status`.
- The problem types `authority-required` (`403`), `invalid-ticket-state`, `suggestion-pending`, and `suggestion-superseded` (`409`), after the existing values of `ProblemDetails.type`.
- References to the shared schemas `IntentLabel`, `ConfidenceBand`, `AiReasonCode`, `AiItemId`, `KbDocumentId`, `KbDocumentVersionTag`, `AssetVersions`, `KbDocumentCitation`, `OrderContextCitation`, `RankedDocument`, `Warning`, `Placeholder`, `StepLatencies`, and `KbDocumentVersion`.
- An example file for every outcome of the new operations, and thirteen shared problem examples.

#### Changed

- `info.description`: the console writes join the `Origin` check and the `Idempotency-Key` list, and the timeouts name the three operations that read from `ai-service`.
- The descriptions of `OrderStatus`, `ShipmentStatus`, and `RefundStatus` say "simulated" instead of naming the `synthetic-dev-only` label, which evaluation reports never use.

### [1.1.0] - 2026-11-11

Adds the own password change, account creation, and password resets that [ADR-0015](../docs/decisions/0015-account-creation-and-password-changes.md) decides, as the [account management design](../docs/design/account-management.md) specifies them. Every change is compatible (CON-19): new operations, a new response field, a narrower response length, and new enum values in responses. Consumers regenerate their code; an older consumer ignores `login_name` (CON-21) and maps the new problem type and the new `violated_rule` values to a safe default (CON-22).

#### Added

- `changeOwnPassword` (`POST /v1/sessions/current/password-changes`), callable by every role: replaces the caller's own password and, when `is_signed_out_elsewhere` is true, ends the other sessions of the account. A wrong current password counts as a sign-in failure and returns `422` with `current_password_incorrect`.
- `createAdminAccount` (`POST /v1/admin/accounts`), for `admin`: creates an active `staff` or `manager` account with the login name `<role>-<number>`, with the next free number or the optional `login_number`.
- `resetAccountPassword` (`POST /v1/admin/accounts/{account_id}/password-resets`), for `admin`: replaces the password of a `staff` or `manager` account and, when `is_signed_out_everywhere` is true, ends every session of it.
- The schemas `Password` (1 to 128 characters, the limits of sign-in, shared by every new password field), `ChangeOwnPasswordRequest`, `CreateAdminAccountRequest`, and `ResetAccountPasswordRequest`.
- The required field `login_name` of `AdminAccountView`, so the admin area shows the login name of every account.
- The problem type `login-name-taken` (`409`), with the shared response `IdempotencyKeyReusedOrLoginNameTaken`, and the `422` responses `InvalidPasswordChange` and `InvalidPasswordReset`.
- The `AccountChangeRule` values `admin_password_unresettable` and `current_password_incorrect`, after the existing values.
- Example files for every outcome of the new operations, and `login_name` in the examples of `listAdminAccounts`, `changeAccountRole`, and `changeAccountStatus`.

#### Changed

- `display_name` in `SessionView` and `AdminAccountView` has at most 100 characters. It narrows only what `backend` sends.
- The `Idempotency-Key` parameter: password fields are not compared, because no password is stored (the exception to ERR-15). The same key with a different password returns the original result.
- `info.description`: the `Origin` check, the `Idempotency-Key` list, the throttle delay, and the responsibility of `backend` for passwords. The `Unauthenticated` response names password changes and resets as a cause of a deleted session.

### [1.0.1] - 2026-11-08

Clarifies three points that version 1.0.0 left open or stated wrongly: an `Idempotency-Key` reused with different path parameters, the responses of the ingress, and the products of an order. Version 1.0.0 did not cover the first case: read literally, `changeAccountRole` and `changeAccountStatus` would return the result of the first account and leave the second unchanged. No field, status code, or problem type changes. Every consumer regenerates its code, because the descriptions change.

#### Changed

- The `Idempotency-Key` parameter, the `IdempotencyKeyReused` response, and the problem type `idempotency-key-reused` in `ProblemDetails`: the same key with different path parameters returns `409 idempotency-key-reused`, as the same key with a different body does.
- `examples/problems/idempotency-key-reused.json`: the summary and the detail now say "a different request".
- Errors, in `info.description`: the ingress answers `413` or `429` before `backend` sees a request, and `502` or `504` when `backend` is unreachable or a write in flight fails, as ADR-0011 states. Version 1.0.0 said that all four come before `backend` sees a request. After `502` or `504` the outcome of a write is unknown, and a retry with the same `Idempotency-Key` cannot repeat its effect (ERR-15).
- `ShopOrderView.lines`: a product appears at most once in an order. The examples already follow this.

### [1.0.0] - 2026-11-05

Contract PR 2. The first version of the `frontend` ↔ `backend` contract, for the operations that the project lead approved on 2026-11-05 ([contracts v1 design, Rollout](../docs/design/contracts-v1.md#rollout)). There is no earlier consumer, so the change has no compatibility impact.

#### Added

- Sessions: `createSession`, `getCurrentSession`, and `deleteCurrentSession`, with the `sessionCookie` security scheme and the `supportiq_session` cookie ([ADR-0009](../docs/decisions/0009-demo-accounts-and-cookie-sessions.md)).
- Shop: `listShopProducts`, `getShopProduct`, `listShopOrders`, `getShopOrder`, `createShopTicket`, `listShopTickets` with its optional `order_id` filter, and `getShopTicket` ([ADR-0013](../docs/decisions/0013-shop-demo-with-read-only-catalog.md)).
- Admin: `listAdminAccounts`, `changeAccountRole`, and `changeAccountStatus` ([ADR-0012](../docs/decisions/0012-roles-v1.md)).
- Health: `checkLiveness` (`GET /health/live`) and `checkReadiness` (`GET /health/ready`).
- Shared schemas in `schemas/`, one file per schema, named after its key in `components.schemas`: `MessageText`, `Money`, `Timestamp`, `ProblemDetails` with the problem types that this version uses, `OrderStatus`, `ShipmentStatus`, and `RefundStatus`.
- `AccountChangeProblemDetails`, the `422` body of `changeAccountRole` and `changeAccountStatus`: a `ProblemDetails` with the extension member `violated_rule` (`AccountChangeRule`), which says why a well-formed change was refused: the admin limits 3 to 5 of ADR-0012, or an unchanged value. The admin area uses it to explain a refusal.
- Reusable parameters (`traceparent`, `Idempotency-Key`, `limit`, `cursor`, and the path identifiers) and one shared response for each error outcome.
- The caller's timeout of 10 000 ms and the bounds of `backend`, under Timeouts.
- An example file for every outcome of every operation, in `examples/<operationId>/` and, for the shared error responses, in `examples/problems/`.

## `ai-service.openapi.yaml`

### [1.2.0] - 2026-12-04

Adds the deferred judgment of [ADR-0045](../docs/decisions/0045-deferred-runtime-judge.md). The change is compatible (CON-19): a new optional response field and a new operation.

#### Added

- `judgment_status` in `DraftReadyOutcome`: `pending` when the draft passed the placeholder and grounding checks but the runtime judge could not finish within the budget; absent or `completed` as before.
- `createDraftJudgment` (`POST /v1/draft-judgments`), with the schemas `DraftJudgmentRequest`, `JudgedDraft`, `JudgedDraftSegment`, and `DraftJudgment` and the responses `InvalidDraftJudgmentRequest` (`422`, a release mismatch included) and `JudgeUnavailable` (`503`).
- The examples `createDraft/judgment-pending.json`, `createDraftJudgment/pass.json`, `createDraftJudgment/fail.json`, `problems/release-mismatch.json`, and `problems/judge-unavailable.json`.

#### Changed

- `AiServiceReasonCode` excludes `judge_pending` and `judge_unavailable`, which only `backend` sets.
- `info.description` names version 1.2.0 and the timeout of `createDraftJudgment`.

### [1.1.0] - 2026-12-02

Adds the runtime judge of the [runtime LLM-as-a-Judge design](../docs/design/runtime-llm-evaluator.md) and the [judge alignment design](../docs/design/judge-alignment-and-honest-outcomes.md). The change is compatible (CON-19): new enum values and optional response fields.

#### Added

- `judge_rejected` in `AiReasonCode`, and the example `createDraft/judge-rejected.json`.
- `judge_flagged` in `AiReasonCode`, a warning only, and the example `createDraft/judge-flagged.json`.
- The optional `evaluation` (`JudgeEvaluation`) and `pipeline_trace` (`PipelineTrace`) of `DraftReadyOutcome` and `NoDraftOutcome`, with the schemas `JudgeScores`, `JudgeVerdict`, `JudgeCriterion`, `RegenerationAttempt`, `TraceStage`, `TraceStageStatus`, and `TraceValue`. Their enum values are `lower_snake_case` (CON-18), and an absent field replaces `null` (CON-08). A `RegenerationAttempt` holds the length of a rejected draft, never its text (ESC-05).

### [1.0.0] - 2026-11-12

Contract PR 1. The first version of the `backend` ↔ `ai-service` contract, from the `ai-service` part of the [contracts v1 design](../docs/design/contracts-v1.md#ai-service-contract-ai-serviceopenapiyaml) and the project lead's decisions of 2026-11-12. There is no earlier consumer, so the change has no compatibility impact. The paths are those that the AI and ML code on `org/main` already serves. Where that code breaks a rule, this contract follows the rule, and the design lists the differences as [work for the join](../docs/design/contracts-v1.md#work-for-the-join-with-the-ai-and-ml-code).

#### Added

- Suggestions: `createAnalysis` (`POST /v1/analyses`), the pipeline up to routing without the LLM, and `createDraft` (`POST /v1/drafts`), the whole pipeline, both with the body `SuggestionRequest` ([ADR-0005](../docs/decisions/0005-intent-independent-retrieval.md)). `createDraft` returns `DraftOutcome`, a union discriminated by `status`: `DraftReadyOutcome` carries the draft, and `NoDraftOutcome` (`abstained`, `escalation_recommended`, `llm_unavailable`) never does. Every failure of the drafting step ends as `llm_unavailable`, and the reason code says which.
- KB: `getKbDocumentVersion` (`GET /v1/kb-documents/{document_id}/versions/{version}`), one version of the loaded KB with the fields of the citation view.
- Releases: `getAssetVersions` (`GET /v1/asset-versions`), the `release_id` and the asset versions of the loaded release manifest (DATA-56).
- Health: `checkLiveness` and `checkReadiness`, which answer `204`. Readiness depends on the release manifest, not on the LLM provider.
- The `serviceToken` security scheme: every operation except the health checks requires `Authorization: Bearer <service token>`, a Secret that `backend` and `ai-service` share, and returns `401 unauthenticated` without it. The project lead decided this on 2026-11-12, because `ai-service` may run on a public host ([ADR-0016, Open questions](../docs/decisions/0016-hosting-on-free-tiers.md#open-questions)).
- Shared schemas in `schemas/`: `IntentLabel`, `ConfidenceBand`, `AiReasonCode`, `DocumentValidity`, `KbDocumentId`, `KbDocumentVersionTag`, `AiItemId`, `AssetVersion`, `AssetVersions`, `OrderContextField`, `OrderContext`, `Citation` with its variants `KbDocumentCitation` and `OrderContextCitation`, `RankedDocument`, `DraftSegment`, `Warning`, `Placeholder`, `StepLatencies`, and `KbDocumentVersion`. `backend` contract 1.2.0 references the last two too.
- The contract's own schemas, among them `PseudonymizedText` (1 to 4 000 characters), `AnalysisIntent` (discriminated by `source`; a staff-chosen intent has no probability), `AiServiceReasonCode` (no code that only `backend` sets), `MaskCountByType`, and `LlmUsage`.
- An example file for every routing recommendation, every draft status, and every problem: `examples/createAnalysis/`, `examples/createDraft/`, `examples/getKbDocumentVersion/`, `examples/getAssetVersions/`, and three new files in `examples/problems/`. A grounding failure has its own example, which ends as `llm_unavailable`.
- Tooling: `redocly.yaml` lints and bundles both contracts with the same rules, `pnpm run mock:ai-service` serves the new mock on port 4012, and `pnpm run check:mock` also checks the service token, the closed request body, and two example files of `ai-service`.

#### Changed

- `supportiq/property-naming` accepts the timestamp `as_of`, which keeps its glossary name. It is the one exception to the `_at` suffix of CON-18.
