# ADR-0043: Deferred runtime judge

- **Status:** Accepted
- **Date:** 2026-12-04
- **Deciders:** project lead, ML engineer, backend engineer, frontend engineer, contracts gatekeeper
- **Related:** [deferred runtime judge design](../design/deferred-runtime-judge.md), [runtime LLM evaluator design](../design/runtime-llm-evaluator.md), [ADR-0018](0018-hosting-of-ai-service-on-modal.md), [ADR-0024](0024-event-schema-of-the-suggestion-progress-stream.md), [ADR-0042](0042-a-gemini-api-key-of-its-own-for-the-runtime-judge.md), [requirements](../product/requirements.md) (FR-03, FR-04, FR-06, NFR-07)

## Context

- The runtime judge runs inside `createDraft`, within the one LLM budget of 10 s (NFR-07), and fails closed: a timeout of the judge discards the draft as `llm_unavailable` ([runtime LLM evaluator design, Goals](../design/runtime-llm-evaluator.md#goals)).
- On 2026-12-04, in the local run, the draft step took about 9.35 s, because its first attempt failed and was retried. The judge got the remaining 0.65 s, timed out, and a draft that had passed both deterministic checks was discarded. The draft of the same session that the judge passed needed about 1.1 s of judge time.
- `ai-service` keeps no state and scales to zero on Modal ([ADR-0018](0018-hosting-of-ai-service-on-modal.md)); `backend` has a job queue with leases and attempts.
- On 2026-12-04, the requester decided: a draft whose judge has not finished is shown to staff with a "judge in progress" tag and judged by a worker; staff may send it or submit it for approval before the verdict, after confirming a pop-up warning; a `fail` verdict keeps the draft visible with a warning, and staff may send it after acknowledging that warning.

## Decision drivers

1. Correctness and safety: no unchecked draft is sent without an explicit staff confirmation; staff stay in control (FR-04); every policy claim stays cited (FR-03).
2. Human control: staff see a usable draft instead of an empty composer when only the judge ran out of time.
3. Reliability: a judgment survives a restart of `ai-service` and is retried.
4. Cost: one more LLM call for a deferred draft whose judge already timed out.

## Considered options

1. Keep the judge synchronous and fail closed (today).
2. Keep the judge's time out of every draft attempt, still synchronous.
3. Defer the judgment to a `backend` worker when the judge cannot finish in time, let staff send before the verdict after a pop-up confirmation, and keep a non-`pass` draft visible with a warning.
4. Return the draft with a "not judged" tag and never judge it.

## Decision

We will choose option 3, as the [deferred runtime judge design](../design/deferred-runtime-judge.md) describes it.

1. When the judge of the first draft cannot start or fails technically inside `createDraft`, and `JUDGE_DEFERRAL_ENABLED` is `true`, `ai-service` returns `draft_ready` with `judgment_status: pending` instead of `NoDraft(llm_unavailable)`. A regenerated draft is never deferred. With the setting `false`, the default, behavior stays as today.
2. `ai-service` adds `createDraftJudgment`, which judges one draft with the same release, retrieval, instructions, model, key, and critical gates as `createDraft`, and never regenerates.
3. `backend` runs the deferred judgment as a job of its claim loop, stores the verdict once in a new table, and cancels it with its suggestion.
4. While a judgment is pending, the suggestion carries the warning `judge_pending`. `sendReply` and `createReplyProposal` refuse with `422` unless staff acknowledge it, which the console does through a pop-up dialog that says the AI judge has not checked the draft yet. A reply or proposal sent this way is marked "sent before the verdict", and a later verdict other than `pass` marks it for review.
5. A `flag`, `fail`, or `insufficient` verdict, or a judgment that ends `unavailable`, adds a warning that staff must acknowledge before they send or propose the draft. This replaces, for deferred drafts only, the rule of the runtime LLM evaluator design that a `fail` draft is discarded.
6. The suggestion progress stream stays open while a judgment is pending, and its event carries `judgment_status`. This extends the event schema of [ADR-0024](0024-event-schema-of-the-suggestion-progress-stream.md).

## Consequences

### Positive

- A draft that passed both deterministic checks is no longer lost because only the judge ran out of time.
- Staff see the draft about as soon as today's drafts arrive, and can use it at once; the pop-up makes every send of an unchecked draft a deliberate choice.
- The deferral can be turned off with one setting.

### Negative

- Staff may send a draft that the judge has not checked (statement 4) or has rejected (statement 5), after a confirmation. Today neither reaches them. A reply sent before a `fail` verdict reaches the customer before anyone knows.
- Four components, both contracts, and the `backend` schema change; the deferred path needs its own tests and measurements.
- A deferred draft costs one more judge call, and staff may wait up to about a minute for a verdict.

### Follow-ups

- Revise the runtime LLM evaluator design and the console UI design once this ADR is accepted.
- Measure the share of deferred drafts and of sends after a non-`pass` verdict ([design, Testing and evaluation](../design/deferred-runtime-judge.md#testing-and-evaluation)).

## Pros and cons of the options

### Keep the judge synchronous and fail closed

- Good, because every draft that staff see has a verdict.
- Bad, because a slow draft is discarded even when it passed both deterministic checks.

### Keep the judge's time out of every draft attempt

- Good, because the judge always has its time, with no new component.
- Bad, because drafts that finish after 7.5 s are lost, and the requester withdrew it on 2026-12-04.

### Defer the judgment

- Good, because the draft reaches staff at once and is still judged, before or after it is sent.
- Bad, because of the size of the change, and because sending before the verdict or after `fail` turns the judge into advice for those drafts.

### Never judge a late draft

- Good, because it is the smallest change.
- Bad, because a draft would reach staff with no verdict at all, which removes the safeguard.

## Validation

- Tests of the design's error table, in every component.
- Before turning the setting on in a deployment: on the shared scenario set and the same release, compare the verdicts of deferred and in-time judgments, and record the share of deferred drafts and the judgment wait (p50, p95).
- Revisit when replies sent before the verdict get a non-`pass` verdict, or staff send `fail` drafts after acknowledgement, more often than the team accepts, or when deferred verdicts differ from in-time verdicts on the same drafts.
