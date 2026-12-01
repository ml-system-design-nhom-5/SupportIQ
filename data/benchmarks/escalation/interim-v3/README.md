# Interim escalation cases (interim-v3)

**Label: interim, not the shared scenario set.**

The mandatory escalation cases of the offline evaluation gate for serving intent model `fit3-v19` with routing configuration `main-untuned-v2` and KB `v2.1` ([ADR-0036](../../../../docs/decisions/0036-intent-model-fit3-v19-release.md)). It is derived verbatim from [`interim-v2`](../interim-v2/README.md), keeping all 41 cases, requests, `as_of` timestamps, injected distributions, and expected outcomes unchanged.

## Status

- **Frozen** on 2026-12-01: the project lead approved the set before any gate run for `fit3-v19`, updating only `set` (`escalation/interim-v3`), `written_for.model_version` (`fit3-v19`), and `written_for.routing_version` (`main-untuned-v2`). [`approval.json`](approval.json) records the approval for `cases.json` (SHA-256 `8e838418671d9db3e5b9b2f5046b97116bcca7bf9f66eb50ae76a3fd231241b2`).
- After approval, `cases.json` keeps every byte and is never edited after a result has been seen ([DATA-23](../../../../docs/rules/data-and-ml.md#splits-and-evaluation-protocol), guardrail 5). A fault is fixed only by a new set. A failing case is reported as it is ([DATA-48](../../../../docs/rules/data-and-ml.md#evaluation-and-reporting)).
- The set never enters training, the tuning of τ, δ, λ, or `relevance_min_score`, or a prompt ([DATA-25](../../../../docs/rules/data-and-ml.md#leakage)).
- Every report that uses the set states the [TEST-26](../../../../docs/rules/testing.md#guardrail-tests) item on the shared scenario set as not met ([ADR-0021, Exception to TEST-26](../../../../docs/decisions/0021-repository-layout-and-ai-ml-migration.md#exception-to-test-26), statement 3).

## What the set is written for

| Item | Value | Source |
|---|---|---|
| Contract | `ai-service` 1.0.0 | [`contracts/ai-service.openapi.yaml`](../../../../contracts/ai-service.openapi.yaml) |
| Model artifact | `fit3-v19` | [`ml/runs/fit3-v19/`](../../../../ml/runs/fit3-v19/README.md), [ADR-0036](../../../../docs/decisions/0036-intent-model-fit3-v19-release.md) |
| Routing configuration | `main-untuned-v2`: τ 0.70, δ 0.10, λ 0.15, sensitive intents `cancel_order`, `request_refund`, `return_product`, and `payment_issue` from 0.10, and 53 sensitive terms | [`routing.json`](../../../../ai-service/routing/main-untuned-v2/routing.json) |
| KB | `v2.1`, with 14 document versions, each in effect from `2026-01-01T00:00:00Z` to `2026-12-31T23:59:59Z`, and no `policy_key` shared | [KB ingestion of v2.1](../../../../eval/kb-ingestion/v2.1/ingestion-report.json) |

## Cases and limits

The 41 cases (31 with an injected distribution, 2 with an injected failure, 2 with a staff choice, and 6 on the real intent model), the 24 expected LLM calls, and all limits are identical to [interim-v2, Cases](../interim-v2/README.md#cases) and [interim-v2, Limits of the set](../interim-v2/README.md#limits-of-the-set), with the 6 `real_model` cases evaluated by `fit3-v19`.
