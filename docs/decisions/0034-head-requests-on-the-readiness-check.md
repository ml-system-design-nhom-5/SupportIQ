# ADR-0034: HEAD requests on the readiness check of `backend`

- **Status:** Accepted
- **Date:** 2026-11-29
- **Deciders:** Project lead
- **Related:** [ADR-0016](0016-hosting-on-free-tiers.md#backend-on-render) (`backend` on Render, statements 5 and 6), [errors and reliability](../rules/errors-and-reliability.md#startup-and-health) (ERR-18), [contracts](../rules/contracts.md) (CON-19, CON-27), [backend wake-up design](../design/backend-wake-up.md), `backend` contract 1.3.0 ([CHANGELOG](../../contracts/CHANGELOG.md))

## Context

- ADR-0016, `backend` on Render, statement 5: the keep-alive is an UptimeRobot monitor that calls `/health/ready` straight on the Render URL every 5 minutes. Statement 6: `/health/ready` runs `SELECT 1` on the database, so the keep-alive may also keep Supabase from pausing the project.
- The free monitor of the demo sends `HEAD`, and it reports a failure for `/health/ready`, as the project lead found on 2026-11-28.
- The `backend` contract declares only `get` on `/health/live` and `/health/ready`, and the router of `backend` registers only `GET` for both ([health router](../../backend/app/platform/web/health.py)). On 2026-11-28, `HEAD /health/ready` on the Render URL answered `405` with `Allow: GET`, and `GET /health/ready` answered `204`.
- So the keep-alive reaches `backend` but never runs the readiness check: it does not touch the database, and its status says nothing about the readiness of `backend`.
- The other callers of the health checks send `GET`. The health check of Render sends "HTTP GET requests to a path you specify" ([Render: Health checks](https://render.com/docs/health-checks), read on 2026-11-28), and the service uses `/health/live` ([deploy guide, Render settings](../../deploy/README.md#render-settings)). The wake request of `frontend` is `GET /health/live` ([backend wake-up design](../design/backend-wake-up.md)).
- A response to `HEAD` carries the header fields of the `GET` response and no body ([RFC 9110, section 9.3.2](https://www.rfc-editor.org/rfc/rfc9110#section-9.3.2)).
- The free plan of UptimeRobot lets a monitor send only `HEAD`, as the project lead checked.

## Decision drivers

1. Reliability: the keep-alive runs the same readiness check as any other caller, so it touches the database and reports the real state (ERR-18, ADR-0016 statement 6).
2. Low complexity: the smallest change to the contract that the existing callers need, with no setting outside the repository.

## Considered options

1. `HEAD` on `/health/ready` only.
2. `HEAD` on `/health/ready` and `/health/live`.
3. No change in `backend`: the monitor sends `GET`.

## Decision

We will use option 1.

1. The `backend` contract adds a `head` operation to `/health/ready`, `checkReadinessHead`, with the security, the parameters, and the statuses of `checkReadiness`: `204`, `500`, and `503`. Its responses have no body. The change is compatible (CON-19): one new operation, so the contract becomes 1.4.0.
2. `backend` answers `HEAD /health/ready` with the readiness use case of `GET /health/ready`: the same database check and timeout, the status that `GET` would give, and no body. It needs no session, like `GET` ([SEC-14](../rules/security-and-privacy.md#authentication-and-authorization)).
3. `/health/live` stays `GET` only. Its two callers, the health check of Render and the wake request, send `GET`, and the keep-alive calls `/health/ready`, because only the readiness check touches the database (ADR-0016, statement 6). A `HEAD` on `/health/live` still gets `405`.
4. This replaces the words "sends `GET /health/ready`" of ADR-0016, `backend` on Render, statement 5, and "keep-alive: GET /health/ready" of the flowchart in ADR-0016, Overview, with `HEAD /health/ready`. The rest of ADR-0016 still holds.

## Consequences

### Positive

- The keep-alive runs `SELECT 1` every 5 minutes again, and its status shows whether `backend` is ready.
- No setting of the monitor depends on what the free plan offers.

### Negative

- The contract gets one operation that only a monitor calls, with its own provider contract tests (CON-27).
- The generated types of `frontend` gain the `head` operation of `/health/ready`, which `frontend` never calls.
- A client that sends `HEAD /health/live` still gets `405`.

### Follow-ups

- The contract, its changelog and examples, the router of `backend`, and their tests, in one commit with the generated code ([change-contract process](../rules/contracts.md#contract-first-process)).
- The term Keep-alive in the [glossary](../glossary.md) and step 10 of the [deploy guide, Setup order](../../deploy/README.md#setup-order) say `HEAD /health/ready`.

## Pros and cons of the options

### `HEAD` on `/health/ready` only

- Good, because it fixes the keep-alive with one operation, and every caller of the health checks works.
- Bad, because the two health checks answer `HEAD` differently.

### `HEAD` on both health checks

- Good, because both checks answer `GET` and `HEAD` alike, as RFC 9110 expects of a general-purpose server.
- Bad, because it adds an operation and its tests that no caller uses.

### No change in `backend`

- Good, because the contract stays as it is.
- Bad, because the fix depends on a monitor setting that the free plan does not offer, and any other client that sends `HEAD` still gets `405`.

## Validation

- Provider contract tests: `HEAD /health/ready` answers `204` with no body when the database answers, and `503` with no body when it does not; `HEAD /health/live` answers `405`.
- After the deploy: `curl --head` on `/health/ready` of the Render URL answers `204`, and the UptimeRobot monitor reports up.
- Revisit when another caller needs `HEAD` on `/health/live`, or when the keep-alive moves to a monitor that sends `GET`.
