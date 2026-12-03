# Testing rules

> **Status:** Active · **Owner:** team · **Last reviewed:** 2026-12-02

Tests are executable specifications. They catch hidden bugs early, protect the guardrails, and keep technical debt from accumulating unseen. A behavior without a test does not exist.

## Test layers

| Layer | Purpose | Location | Tools | Rules |
|---|---|---|---|---|
| Unit | Domain and application logic: routing, abstention, validity checks, reranking, ticket state | `tests/unit/`, `*.test.ts` | pytest, Hypothesis, Vitest | No network, no database, no file system; fakes only |
| Component (UI) | Interactions of design-system and feature components; their variants and states are stories ([UI-04](ui.md#design-system-structure), [UI-23](ui.md#states)) | `*.test.tsx`, stories | Vitest, Testing Library, Storybook with axe | Interact like a user; select by role and label |
| Adapter and integration | Database, retriever, LLM, and HTTP adapters | `tests/integration/` | pytest | Local instances or fakes; default CI never calls a real LLM |
| Contract | Each component matches `contracts/` | `tests/contract/` | Schemathesis, Prism mocks | Every outcome of every operation ([contracts.md](contracts.md#contract-tests)) |
| UI flow | The Playwright tests that [TEST-01](#required-tests-per-change) allows; the scenarios of [TEST-27](#end-to-end-scenarios) stay here until `e2e/` exists | `frontend/e2e/` | Playwright with axe | The production build against Prism |
| End-to-end | The scenarios of [TEST-27](#end-to-end-scenarios) across all components | `e2e/` | Playwright with axe | Few tests; no case that a lower layer shows ([TEST-01](#required-tests-per-change)) |
| Evaluation | Macro-F1, Recall@3, groundedness, robustness, escalation | `eval/` | Python | Reproducible; reported against the baseline ([data-and-ml.md](data-and-ml.md#evaluation-and-reporting)) |

## Required tests per change

**TEST-01.** Each behavior is tested once, at the lowest layer that can show it: rules and mappings in unit tests of the domain or of `model/`, and interactions in component or handler tests. A Playwright test covers only a scenario of [TEST-27](#end-to-end-scenarios), an action count of [UI-41](ui.md#console-interaction), a guardrail test of [TEST-26](#guardrail-tests), or behavior that needs a real browser, such as focus and cookies. A higher layer checks only its own wiring and does not repeat the cases of a lower layer. Guardrail tests and contract tests may repeat a case on purpose. Playwright tests that already exist, or that an Approved design lists, are kept; they are moved or removed only in a separate PR ([WF-12](workflow.md#pull-requests)). Each kind of change requires these tests in the same PR:

| Change | Required tests |
|---|---|
| New or changed domain rule | Unit tests for the normal case, the cases of [Edge cases](#edge-cases) that apply to the rule, and every error; a property-based test when the rule has an invariant |
| New or changed use case | Unit tests with fakes for every port outcome, including each port failure |
| New or changed endpoint | A handler test for each status and problem type that the contract lists for the operation, without repeating the branches of the use case, plus provider contract tests |
| New or changed adapter | Integration tests, including timeout, connection error, malformed response, and error mapping |
| New or changed UI component | Component tests for each interaction, and stories for every variant and state ([UI-04](ui.md#design-system-structure)), each with an accessibility check |
| New or changed user flow | Component tests of its screens, and Playwright tests only for the cases listed above |
| Bug fix | A regression test that fails before the fix and passes after it, in the same PR |
| Change to AI behavior (model, threshold, prompt, routing, retrieval) | An evaluation run compared with the previous version and the baseline |

## Writing tests

**TEST-02.** One behavior per test. A test follows Arrange, Act, Assert, with the three parts visually separated.

**TEST-03.** Test names state the unit, the scenario, and the expected result:

```python
def test_route_abstains_when_all_documents_are_expired() -> None: ...
def test_record_decision_is_idempotent_for_repeated_key() -> None: ...
```

```typescript
describe("DraftEditor", () => {
  it("disables Send reply until every warning is acknowledged", () => { ... });
});
```

**TEST-04.** Tests contain no logic: no loops, no conditionals, no try/except. Use parametrized tests for tables of cases.

**TEST-05.** Test data is built with builders or factories that set sensible defaults; a test overrides only the fields that matter to it. Magic values in tests have names.

**TEST-06.** Tests assert outcomes (returned values, state, emitted events, rendered output), not implementation details (private calls, call order) unless the call itself is the behavior, such as "no reply is sent".

**TEST-07.** Every assertion is specific. Asserting only "no exception" or "result is not None" is forbidden.

**TEST-08.** Test code follows the same rules as production code: naming, types, no duplication of knowledge, no dead code.

## Test doubles

**TEST-09.** Prefer fakes (working in-memory implementations of ports) over mocks. Mocks are allowed only at ports, and only to verify that a command was issued or not issued.

**TEST-10.** Never mock what you do not own. Wrap third-party libraries in an adapter and fake the port.

**TEST-11.** Cross-component tests use mocks generated from `contracts/`, never hand-written imitations.

## Edge cases

**TEST-12.** Tests for domain rules and boundaries consider at least:

- empty, single-element, and maximum-size inputs;
- whitespace-only text, very long text, and non-ASCII text;
- typos and unusual phrasing (Bitext `tags` slices);
- values exactly at, just below, and just above every threshold;
- validity boundaries: `effective_start_at == as_of`, `effective_end_at == as_of`, overlapping versions;
- unknown enum values and missing optional fields;
- duplicate requests with the same idempotency key;
- timeouts, retries, and partial results.

## Property-based tests

**TEST-13.** Pure domain logic with invariants has property-based tests (Hypothesis, fast-check). Required invariants include:

- routing never returns a draft unless a valid KB document version supports it, apart from a draft that states the missing information (ESC-04);
- reranking never returns an expired document in the top-k;
- a recorded decision always references the suggestion version staff saw.

## Determinism and isolation

**TEST-14.** Tests are deterministic: fixed seeds, a frozen or fake clock, no real time waits (`sleep` is forbidden in tests).

**TEST-15.** Tests run in random order and in parallel. A test that depends on another test or on execution order is a defect.

**TEST-16.** Unit tests cannot open network connections; the test runner blocks them.

**TEST-17.** Each test creates and cleans up its own data. Shared mutable fixtures are forbidden.

**TEST-18.** Test data is synthetic. Real personal or transaction data is forbidden.

## Flaky and skipped tests

**TEST-19.** A flaky test is a defect. It is quarantined within one working day with a `tech-debt` issue and fixed within the milestone. Automatic reruns to hide flakiness are forbidden.

**TEST-20.** A skipped or expected-to-fail test MUST reference an issue and a removal condition. Skips without an issue fail CI. Commented-out tests are forbidden.

## Coverage

**TEST-21.** Branch coverage is measured on every PR:

| Scope | Minimum branch coverage |
|---|---|
| Domain and application layers | 90% |
| Each component overall | 80% |

**TEST-22.** A PR MUST NOT lower the coverage of the packages it touches. Generated code is excluded.

**TEST-23.** Coverage is a floor, not a goal. Tests written only to raise coverage, without meaningful assertions, are rejected in review.

**TEST-24.** At each milestone, mutation testing SHOULD run on domain modules to find tests that pass without checking behavior. Surviving mutants in guardrail logic are fixed.

## Speed

**TEST-25.** A single unit test SHOULD run in under 100 ms. A component's full unit suite SHOULD run in under 30 s. Slow tests move to the integration layer.

## Guardrail tests

**TEST-26.** These tests MUST exist and pass at all times. Removing or weakening one requires an ADR.

- No code path sends a reply without a staff action.
- A customer never sees a draft before staff send a reply.
- No `ai-service`, `/v1/console/`, or `/v1/admin/` endpoint performs a refund, an order creation or change, or any other transaction; customer-initiated `/v1/shop/` cart and simulated order endpoints perform no real payment or refund and enforce the `customer` role and object-level ownership ([ADR-0040](../decisions/0040-shop-demo-cart-ordering-and-mock-orders-schema.md), [SEC-17](security-and-privacy.md#authentication-and-authorization)).
- The AI abstains when no valid source supports the claims a draft would make.
- Every draft segment that states a fact or a policy carries a citation of the right kind: a policy cites a valid KB document version, and a fact about the order cites a field of the order context sent with the request ([ADR-0014](../decisions/0014-citations-to-order-context.md)).
- Mandatory escalation cases from the shared scenario set are routed correctly.
- `backend` switches to manual handling when `ai-service` fails, times out, or returns an unknown status.
- Actions that require authority (FR-06) are rejected for roles without it.
- No reply is accepted while a part of the current suggestion is `pending`, and no intent override is accepted before an intent is known, so a `requires_authority` result is always known before a send.
- Confidential data never appears in logs (a test captures log output and checks for it).
- No password sent to `backend` appears in an idempotency record, a response body, a log line, a span, or an audit log entry. The test sends a known password through every operation that takes one ([ADR-0015](../decisions/0015-account-creation-and-password-changes.md), [ERR-15](errors-and-reliability.md#idempotency)).
- Seeded personal values of the ticket never appear in any request that `backend` sends to `ai-service`, nor in any LLM payload captured by a fake LLM adapter (FR-09, NFR-06).
- When pseudonymization fails, `backend` makes no call to `ai-service` ([SEC-36](security-and-privacy.md#pseudonymization)).
- No reply or reply proposal body that contains a placeholder is accepted ([SEC-38](security-and-privacy.md#pseudonymization)).
- An admin cannot call any `/v1/shop/` or `/v1/console/` operation, and no other role can call a `/v1/admin/` operation ([SEC-41](security-and-privacy.md#authentication-and-authorization)).
- `UPDATE` and `DELETE` on the audit log are rejected by the database ([SEC-39](security-and-privacy.md#audit-log)).
- `backend` connects only to its database, `ai-service`, and the telemetry destination in its settings, and `ai-service` only to the hosts on the egress allow-list ([SEC-40](security-and-privacy.md#transport-and-runtime)).
- No admin operation returns or changes a customer account ([SEC-41](security-and-privacy.md#authentication-and-authorization)).

## End-to-end scenarios

**TEST-27.** The end-to-end suite covers at least:

- a draft approved and sent;
- a draft edited and sent;
- an abstained ticket handled manually;
- a low-confidence ticket where staff confirm the intent and a draft follows;
- an escalation handled by a manager;
- a ticket where authority is required: a staff proposal sent by a manager;
- an intent correction that produces a new draft;
- `ai-service` unavailable, then a retry that produces a draft after it recovers;
- a draft whose pseudonyms appear restored in the console, and a placeholder that blocks sending until it is replaced;
- an admin role change that takes effect on the account's next request.
