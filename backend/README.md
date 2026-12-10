# backend

`backend` is the SupportIQ component that owns sign-in, the read-only shop, the ticket workflow behind `/console`, internal accounts, the simulated commerce data, the pseudonym maps, and the audit log ([ADR-0001](../docs/decisions/0001-system-architecture.md)). It implements the [backend foundation design](../docs/design/backend-foundation.md), the [account management design](../docs/design/account-management.md), the [backend ticket workflow design](../docs/design/backend-ticket-workflow.md), and the [personal-data leak fixes design](../docs/design/personal-data-leak-fixes.md) against [`contracts/backend.openapi.yaml`](../contracts/backend.openapi.yaml) 1.4.0, and it calls `ai-service` through [`contracts/ai-service.openapi.yaml`](../contracts/ai-service.openapi.yaml) 1.0.0. The ticket workflow lands in steps on the branch `build/ticket-workflow` ([design, Rollout](../docs/design/backend-ticket-workflow.md#rollout)): `listConsoleTickets`, `getConsoleTicket`, `recordTicketView`, `createSuggestion`, `getSuggestionEvents`, `createReplyProposal`, `sendReply`, `createEscalation`, `getConsoleKbDocumentVersion`, `getConsoleReport`, and `getAdminVersions` are served, and `backend export-decisions` runs. `backend import-tickets` is postponed ([Known limits](#known-limits)), and pseudonymization runs the named-entity detector of [ADR-0017](../docs/decisions/0017-named-entity-model-from-its-release-url.md), which the project lead adopted on 2026-11-16, with the rule detectors and the pre-send check of [ADR-0029](../docs/decisions/0029-rule-based-detectors-and-a-pre-send-check.md).

## Run and test

Both commands run in `backend/`, after [Set up](#set-up).

```bash
uv run --env-file .env backend serve --host 127.0.0.1 --port 8000
```

```bash
uv run --env-file .env pytest
```

The tests need a running PostgreSQL 17 and the two URLs of `.env`. Each pytest worker creates, migrates, and drops its own database, so the tests never touch the `supportiq` database.

## Set up

These steps work from a fresh clone.

1. Install [uv](https://docs.astral.sh/uv/) 0.11.11 or later. It installs the Python version of [`../.python-version`](../.python-version).

2. Install PostgreSQL 17 and start it. The rest of this guide uses port 5433, because another PostgreSQL may use 5432. With Homebrew:

   ```bash
   brew install postgresql@17
   ```

   Then set `port = 5433` in `$(brew --prefix)/var/postgresql@17/postgresql.conf`, which the install created, and start the server:

   ```bash
   LC_ALL=en_US.UTF-8 "$(brew --prefix postgresql@17)/bin/pg_ctl" -D "$(brew --prefix)/var/postgresql@17" -l "$(brew --prefix)/var/log/postgresql@17.log" start
   ```

   `LC_ALL` avoids the macOS failure `postmaster became multithreaded during startup`.

3. Create the owner role and the database. Choose your own password. The owner needs `CREATEROLE` to create `supportiq_app` and `CREATEDB` because the tests create databases.

   ```bash
   "$(brew --prefix postgresql@17)/bin/psql" -p 5433 -d postgres -c "CREATE ROLE supportiq_owner LOGIN CREATEDB CREATEROLE PASSWORD 'replace-with-owner-password'"
   "$(brew --prefix postgresql@17)/bin/psql" -p 5433 -d postgres -c "CREATE DATABASE supportiq OWNER supportiq_owner"
   ```

4. Install the locked dependencies:

   ```bash
   uv sync --locked
   ```

5. Create your settings. `.env` is ignored by git, and its values never leave your machine. Replace every placeholder, and use the same owner password as in step 3. A `.env` made before the ticket workflow needs the three new required settings `AI_SERVICE_BASE_URL`, `AI_SERVICE_TOKEN`, and `BACKEND_BUILD_VERSION` of `.env.example`; without them `backend` does not start. Every deployment sets `BACKEND_BUILD_VERSION` too, to the commit SHA of the build, as CI does; a replica without it does not start. A `.env` made before verified TLS also needs `DATABASE_TLS=disable` of `.env.example`, and no query in its two URLs: without it, `backend` asks the local cluster for verified TLS and cannot connect ([TLS to the database](#tls-to-the-database)).

   ```bash
   cp .env.example .env
   ```

6. Create `supportiq_app`, apply the migrations, and load the seed:

   ```bash
   uv run --env-file .env backend create-app-role
   uv run --env-file .env backend migrate
   uv run --env-file .env backend seed
   ```

CI builds the [`Dockerfile`](Dockerfile), and Render runs it in the demo deployment ([ADR-0016](../docs/decisions/0016-hosting-on-free-tiers.md)). The local run of the whole system runs the same image with Docker, against a PostgreSQL 17 of its own, so it needs none of the steps above; it also lets you run the tests against that database ([local run guide](../docs/guides/local-run.md#run-the-backend-tests-against-the-local-database)).

## Commands

Every subcommand validates the settings first. A missing or invalid setting stops it with exit status 2 and a `settings.invalid` line that names the setting ([ARCH-34](../docs/rules/architecture.md)). A one-off command that fails exits with status 1, and so does `backend serve` when the named-entity model is not installed ([ERR-17](../docs/rules/errors-and-reliability.md)); each process loads that model once. `backend serve` ends with the status of uvicorn, such as 3 when the port is taken.

| Command | Runs as | What it does |
|---|---|---|
| `backend serve --host <host> --port <port>` | `supportiq_app` | Runs one replica |
| `backend create-app-role` | owner | Creates or updates `supportiq_app` with the password of `DATABASE_URL_APP`, from [`create_app_role.sql`](app/migrations/create_app_role.sql). It refuses a role that has `SUPERUSER`, `REPLICATION`, or `BYPASSRLS` |
| `backend migrate` | owner | Applies every migration |
| `backend seed` | owner | Loads [`seed/synthetic-dev-only-v2.json`](seed/synthetic-dev-only-v2.json) into an empty database. It fails on a seeded database and changes nothing. [`seed/README.md`](seed/README.md) tells how the file is made from the shared order file |
| `backend seed --if-empty` | owner | Loads the seed as `backend seed` does when the tables that the seed writes hold no row. When one of them holds a row, it changes nothing, logs `seed.skipped`, and exits with status 0. The check and the inserts share one transaction. The local run calls it at every start ([local run design](../docs/design/local-run.md#data-and-contracts)) |
| `backend reset` | owner | Empties every backend table and seeds again in one transaction. It asks first; `--yes` skips the question |
| `python -m tests.trials.named_entity_trial <path>`, with `uv run` | — | Runs the trial of the named-entity detector on [its `synthetic-dev-only` set](tests/trials/synthetic-dev-only-named-entity-trial-v1.json) and writes the report to `<path>`, a file in the git-ignored folder `exports/` ([design, Choice 1](../docs/design/backend-ticket-workflow.md#choice-1-the-named-entity-library)). It needs no database |
| `backend export-decisions --start-at <timestamp> --end-at <timestamp> --output <path>` | `supportiq_app` | Writes one JSON line per ticket closed or escalated in [`start_at`, `end_at`) for the evaluation and the product-value study ([design, The decision-record export](../docs/design/backend-ticket-workflow.md#the-decision-record-export)). The path must resolve inside the git-ignored folder `exports/` of the working directory, after `..` and symbolic links; any other path stops the command before anything is read (SEC-33) |

Run the seed and reset commands in `backend/`, because the path of the seed file is relative to the working directory.

Each export record holds the ticket ID, the handling mode, the study pair and batch when present, the times and the handling time, the current suggestion, and every staff decision with its reason codes and `change_ratio`. The current suggestion holds its trigger, the intent override, the pseudonymized message, and the stored results without the embedded analysis, latencies, mask counts, LLM usage, or staff note. A field without a value is left out. No record holds a reply body, a staff note, an account, or a value of the pseudonym map, and a ticket without a map has no text (SEC-33, SEC-37).

| Check | Command |
|---|---|
| Format | `uv run ruff format --check .` |
| Lint | `uv run ruff check .` |
| Types | `uv run pyright` |
| Layer and feature boundaries | `uv run lint-imports` |
| Unit tests only | `uv run pytest tests/unit` |
| Coverage | `uv run --env-file .env pytest --cov --cov-report=`, then the two reports below |

```bash
uv run coverage report --fail-under=80
uv run coverage report --fail-under=90 --include="*/app/*/domain/*,*/app/*/application/*"
```

## Demo accounts

`backend seed` creates these accounts ([ADR-0009](../docs/decisions/0009-demo-accounts-and-cookie-sessions.md)). Each person chooses the passwords in their own `.env`, one per role: `SEED_PASSWORD_CUSTOMER`, `SEED_PASSWORD_STAFF`, `SEED_PASSWORD_MANAGER`, and `SEED_PASSWORD_ADMIN`. Passwords are never written in the repository.

Every account can then change its own password, and an admin can create `staff` and `manager` accounts, with login names such as `staff-3`, and reset their passwords ([ADR-0015](../docs/decisions/0015-account-creation-and-password-changes.md)). Admin and customer accounts come only from the seed. `backend reset` restores the seeded accounts and passwords.

| Login name | Role |
|---|---|
| `customer-1`, `customer-2`, `customer-3` | `customer` |
| `staff-1`, `staff-2` | `staff` |
| `manager-1`, `manager-2` | `manager` |
| `admin-1`, `admin-2` | `admin` |

All seed data is simulated and labeled `synthetic-dev-only`. The customers, the catalog, and the orders come from the shared order file of groups 2 and 5, converted as [ADR-0040](../docs/decisions/0040-shared-order-file-as-the-source-of-the-commerce-seed.md) decides; [`seed/README.md`](seed/README.md) is the manifest of the folder. `customer-1`, `customer-2`, and `customer-3` are Bui Thi An, Phan Van An, and Vu Thanh Linh, with 15, 1, and 7 orders, and prices are in VND.

## Layout

```text
backend/
├── app/
│   ├── platform/           # Clock, errors, events, settings, database, logging, tracing, web
│   ├── audit/              # The insert-only audit log
│   ├── idempotency/        # Records of retryable writes and the idempotency guard
│   ├── accounts/           # Sign-in, sessions, roles, internal accounts, and passwords
│   ├── commerce/           # The read-only catalog, orders, shipments, and refunds
│   ├── tickets/            # Tickets, messages, the console workflow, replies, and decisions
│   ├── suggestions/        # Suggestions, the job queue, the ai-service client, and its two reads
│   ├── pseudonymization/   # The detectors, the pre-send check, and the pseudonym map; only it reads the map (SEC-37)
│   ├── reports/            # The manager report and the decision-record export, read-only
│   ├── composition_root/   # The only place that wires everything: the command and the app
│   ├── migrations/         # Alembic migrations and the SQL script of supportiq_app
│   └── generated/          # Models generated from the backend contract; never edited by hand
├── seed/                   # The seed file, the script that makes it, and its manifest (README.md)
├── tests/
│   ├── unit/               # Domain and application, with fakes; the network is blocked
│   ├── integration/        # PostgreSQL, HTTP flows, and guardrails/, as supportiq_app
│   └── contract/           # Schemathesis, every documented outcome, and the role table
├── typings/                # Type stubs of the packages that ship none
├── Dockerfile
└── pyproject.toml          # Dependencies and the configuration of every tool
```

Each feature has the layers of [ARCH-16](../docs/rules/architecture.md):

| Layer | Holds | May use |
|---|---|---|
| `domain/` | Types, rules, errors, and ports as `Protocol` classes | The standard library, the public API of `platform` for the root error of [PY-20](../docs/rules/python.md) and for shared errors, types, and pure functions, and the public API of a feature below it for its identifiers and errors ([ARCH-11](../docs/rules/architecture.md)). No third-party package is reachable from it |
| `application/` | Use cases, which alone commit transactions (PY-41) | `domain/` and public APIs |
| `adapters/` | PostgreSQL and other implementations of the ports | `domain/` of the feature, and public APIs |
| `api/` | Routes and the mapping between contract models and domain types | `application/`, `domain/`, and `generated/` |

Features depend on each other in one direction, `reports`, `tickets`, `suggestions`, `pseudonymization`, `commerce`, `accounts`, then `audit` and `idempotency`, then `platform`, and only through the `__init__.py` of the feature, its public API (ARCH-17, ARCH-18). `suggestions` reads and links ticket rows through the ports `SuggestionTickets` and `TicketAuthority`, which an adapter of `tickets` implements. Only `pseudonymization` imports its own internals, and its public API offers exactly two functions to the others: `PseudonymizeMessage.pseudonymize` and `RestorePseudonyms.restore` (ADR-0010, item 6). The console's views reuse the mappings of other features: the composition root passes `to_order_view` and `to_money` of `commerce.api.shop` as `OrderViewMappers`, and `to_asset_versions_view` of `suggestions.api.admin`, together as `ConsoleViewMappers`, so `tickets` never imports the interface of `commerce` or `suggestions` (ARCH-21, ARCH-22, CODE-55). `reports` reads the tables of other features with its own SQL and imports none of their adapters. `uv run lint-imports` enforces this with the contracts in [`pyproject.toml`](pyproject.toml). `platform` has two more public entry points: `platform.web` for the interface layers, and `platform.persistence` for the PostgreSQL adapters.

The generated models are written by two commands, one per contract, and CI fails when a committed file differs. The models of `ai-service` live in `suggestions/adapters/generated/`, because only the adapters of `suggestions` read them:

```bash
uv run datamodel-codegen
uv run datamodel-codegen --profile ai-service
```

## Database

- `backend serve` connects only as `supportiq_app`, which has `SELECT` on commerce data and no `UPDATE` or `DELETE` on the audit log or on customer messages ([design, Database roles and privileges](../docs/design/backend-foundation.md#database-roles-and-privileges)). It can insert `staff` and `manager` accounts and update password hashes, never delete an account, and a trigger refuses an `admin` account from every role but the owner ([migration `r0002`](../docs/design/account-management.md#migration-r0002)). The tests connect the same way, so they prove the privileges.
- To add a migration, add one file to [`migrations/versions/`](app/migrations/versions/) that follows `r0001_foundation_schema.py`: one schema change, raw SQL, the privileges of every new table, and a working downgrade (PY-40). `tests/integration/schema/test_migration.py` runs upgrade and downgrade.
- Every table of the backend is listed in [`migrations/tables.py`](app/migrations/tables.py), which `reset` empties.
- Migration `r0003` adds the tables of the ticket workflow ([design, Tables](../docs/design/backend-ticket-workflow.md#tables)). Triggers keep a final suggestion part and a stored request unchanged, and let `tickets.status` change only along the state machine. `supportiq_app` may only select and insert pseudonym maps, replies, proposals, escalations, and staff decisions.
- Migration `r0004` adds `reply_ratings` and the audit event type `reply.rated` ([reply ratings design](../docs/design/reply-ratings.md#data-and-contracts), ADR-0041). `supportiq_app` may only select and insert ratings, so a rating never changes.
- Migration `r0005` adds `draft_judgments`, the deferred judgments of ready drafts, with the job columns of `suggestion_jobs` ([deferred runtime judge design](../docs/design/deferred-runtime-judge.md), ADR-0045). The trigger `draft_judgments_final_judgments_stay_final` keeps a final judgment unchanged. The judge was reverted after `r0005` had reached the deployed database, so `r0006` drops the table and its trigger function, and `r0007` creates them again unchanged when the judge comes back. All three stay in the chain (PY-40).
- Migration `r0008` installs the extension `unaccent`, so the search of `listConsoleTickets` matches a customer's name ignoring accents ([inbox search and filters design](../docs/design/inbox-search-and-filters.md)). It adds no table and no column, and its downgrade removes the extension.

### TLS to the database

`DATABASE_TLS` sets the TLS of every database connection ([SEC-28](../docs/rules/security-and-privacy.md#transport-and-runtime), [deploy guide, TLS to PostgreSQL](../deploy/README.md#tls-to-postgresql)):

- `verify-full`, the default: the database adapter connects over TLS, requires a server certificate signed by the one authority of `DATABASE_CA_FILE`, and checks that the certificate names the host of the URL. A failed check is a `DatabaseUnavailableError`. Python checks certificates strictly, so the authority needs the extensions of a CA (basic constraints, key usage, and key identifiers).
- `disable`: the adapter passes `ssl=False` to asyncpg, so no connection uses TLS, whatever `PGSSLMODE` the shell holds. Only a database on the same host uses it: the local cluster (`.env.example`), the service of the CI job `backend-tests`, and the integration tests, which set it in `build_settings` and `build_environment`, so `uv run pytest` needs only the two URLs.

A database URL holds no query. Any query, such as `?ssl=require`, stops `backend` with `settings.invalid` that names the setting of the URL, never its value. The composition root creates the engine at startup, in `serve` and in each one-off command, so with `verify-full`, a `DATABASE_CA_FILE` that holds no certificate stops `backend` there with `settings.invalid` that names `database_ca_file`. With `disable`, the file is never read.

The default of `DATABASE_CA_FILE` is [`certs/supabase-root-ca.crt`](certs/supabase-root-ca.crt), relative to the working directory, like the seed file `seed/synthetic-dev-only-v2.json`: `backend/` in a clone, and the working directory of the image, which copies `certs/`. It is a public certificate, not a secret:

| Field | Value |
|---|---|
| Subject and issuer | `C=US, ST=Delware, L=New Castle, O=Supabase Inc, CN=Supabase Root 2021 CA`, a self-signed root |
| Valid until | 2031-04-26 10:56:53 UTC |
| SHA-256 fingerprint | `80:70:25:AD:50:D4:ED:21:9D:2C:9C:7D:29:9C:00:4F:82:4E:B0:0C:F7:F6:5A:FE:F6:07:D0:7B:72:E6:CA:FA` |
| SHA-256 of the file | `700723581420dd1ac98fd7e9ac529f0ef210eadcaf87fc868a3ad7d114c2f3b7` |
| Source | The Supabase dashboard, Database Settings, SSL Configuration, Download certificate, on 2026-11-17 |

`tests/unit/platform/test_database_tls.py` fails when the file no longer has this SHA-256, so the trusted authority changes only together with this table.

## Suggestion jobs

Each replica runs one claim loop with `SUGGESTION_WORKERS_PER_REPLICA` slots, started and stopped by the lifespan of the app ([ADR-0011](../docs/decisions/0011-deployment-and-runtime-topology.md#suggestion-job-queue), ARCH-41). A use case that creates a suggestion wakes the loop of its replica after the commit; otherwise the loop polls every `SUGGESTION_QUEUE_POLL_MS`. A job pseudonymizes the message first, in its own transaction, and sends nothing when that fails (SEC-36). The first successful run of a ticket inserts its pseudonym map and every later run only compares with it; a failed run keeps no row of its map, and a storage error leaves the job to its lease instead of failing it ([ADR-0020](../docs/decisions/0020-storage-errors-of-the-pseudonym-map.md)). It then calls `createAnalysis` and `createDraft` in parallel, or only `createDraft` with an intent override, and stores each result only while its attempt and its suggestion are current (ERR-22). A draft that cites an order field the request did not carry is a response outside the contract, and its part becomes unavailable. Every failure inside the loop is logged once with its own error type, and the loop goes on; a job claimed again after its lease cancels its earlier attempt on the same replica. A job of a stopped replica is claimed again when its lease expires. The tests of the HTTP operations create the app with `BackgroundWork.NONE`, so no job runs behind their back. Every test that creates the app passes an in-memory ai-service as `ai_service_transport`, so no test calls ai-service over the network (TEST-16).

When `createDraft` answers a ready draft with `judgment_status` `pending`, the job stores the draft and queues its judgment in the same transaction ([ADR-0045](../docs/decisions/0045-deferred-runtime-judge.md)). The same loop claims judgment jobs after suggestion jobs, with the same lease and attempts. A judgment job sends the stored request and draft to `createDraftJudgment` within `AI_SERVICE_JUDGMENT_TIMEOUT_MS` and stores the verdict once. A `503` leaves the judgment to a later attempt, and the last attempt ends it `unavailable`. A refused request (`422`) or an answer outside the contract ends it `unavailable` at once. A judgment whose suggestion is no longer current ends `cancelled`, which the console shows as `unavailable`.

## Suggestion progress stream

`getSuggestionEvents` streams the part statuses of the current suggestion while a part or the deferred judgment of its draft is `pending` ([ADR-0022](../docs/decisions/0022-server-sent-events-for-suggestion-progress.md), ADR-0045). Each event holds only the suggestion ID, the two statuses, and `judgment_status` when the draft has a deferred judgment; the console reads any text with `getConsoleTicket`. A stream learns of a change from a wake-up after a commit of its replica, or from a re-read every `SUGGESTION_EVENTS_POLL_MS`, and ends after at most `SUGGESTION_EVENTS_MAX_MS`. At shutdown, uvicorn waits `GRACEFUL_SHUTDOWN_TIMEOUT_MS` for open responses, then cancels them, and `EventSource` reconnects ([ADR-0023](../docs/decisions/0023-graceful-shutdown-of-suggestion-progress-streams.md), Proposed). [`.env.example`](.env.example) lists these settings.

## Events

Every log line is one JSON object on standard output, with the attributes of an allow-list. The catalog is [`platform/domain/events.py`](app/platform/domain/events.py) ([LOG-12](../docs/rules/logging-and-observability.md)).

| Event | When |
|---|---|
| `startup.completed`, `shutdown.started` | A replica starts or stops |
| `settings.loaded`, `settings.invalid` | The settings are read; `settings.invalid` names the settings, never a value |
| `request.completed` | Every request ends, with the route template, the method, the status, and the duration |
| `request.failed` | A request fails unexpectedly, with the error type |
| `database.call_failed` | A database call fails or a timeout fires, and the request answers `503` |
| `log.forwarded` | A library logs at `warning` or above; the message is redacted |
| `session.created`, `sign_in.failed`, `sign_in.throttled` | Sign-in outcomes, never with a login name |
| `permission.denied` | A role calls an operation that it may not use |
| `account.role_changed`, `account.status_changed` | An admin changes an internal account |
| `account.created`, `account.password_reset` | An admin creates a `staff` or `manager` account, or resets its password, with the target account and never a login name or a display name |
| `account.password_changed` | An account changes its own password, with whether its other sessions ended |
| `password_change.failed`, `password_change.throttled` | A password change refused because the current password was wrong, or because the login name reached the sign-in failure limit |
| `ticket.created` | A customer creates a ticket, with `ticket_id` |
| `reply.rated` | A customer rates the reply of a ticket, with `ticket_id` (ADR-0041) |
| `ticket.viewed`, `ticket.manual_handling_started` | Staff open a ticket; the AI of a ticket could not run, with the reason code |
| `suggestion.requested`, `suggestion.superseded`, `suggestion.part_cancelled`, `suggestion.completed` | A suggestion is created, replaced by a newer one, has its running calls cancelled, or ends with its draft status |
| `suggestion_job.claimed`, `suggestion_job.lease_expired`, `suggestion_job.failed` | The claim loop claims a job, ends a job without attempts left, or logs a failure once and goes on |
| `judgment.queued`, `judgment.completed`, `judgment.unavailable` | A ready draft is stored with its judgment deferred; the judgment is stored with its verdict; or it ends without one, with `judgment_end_cause` (ADR-0045) |
| `suggestion_stream.ended`, `suggestion_stream.failed` | A progress stream ends by itself, with `stream_end_reason` (`no_pending_part`, `ticket_not_open`, or `time_limit`), or ends because a re-read failed, with the error type |
| `pseudonymization.failed` | Pseudonymization fails closed: at `error` for a defect, at `warning` for a text over 4 000 characters, which is handled input (ADR-0010, Failure handling). Personal data that the pre-send check finds is a defect: `reason_code` is `personal_data_left`, and `pseudonym_type` names the type of the placeholder or value next to it, never the value (ADR-0029) |
| `pseudonym.restore_failed` | A pseudonym of stored AI text is missing from the map |
| `ai_service.called`, `ai_service.call_failed`, `ai_service.contract_violated` | A call to `ai-service` answers, times out or fails, or is refused with `4xx` or answered outside the contract. A KB document read logs the failure once with these events: `ai_service.call_failed` with `503 not-ready` when `ai-service` cannot answer, and `ai_service.contract_violated` with `500 internal-error` when it answers outside its contract, never also as `database.call_failed` or `request.failed` |
| `intent.overridden`, `reply_proposal.submitted`, `reply.sent`, `ticket.escalated`, `decision.recorded` | Staff choose an intent, submit a reply for a manager to send, send a reply, or escalate a ticket; `decision.recorded` follows a reply on a draft and every escalation |
| `report.built`, `decisions.exported` | A manager reads the report of a period; `backend export-decisions` writes its file |
| `command.failed` | A one-off command fails, with the error type |
| `database.migrated`, `database_role.applied` | A one-off database command succeeds |
| `seed.loaded`, `seed.skipped`, `seed.reset`, `seed.reset_cancelled` | The seed and reset commands; `seed.skipped` when `seed --if-empty` finds the seed rows already there |

Every request has a trace with its database spans, and ticket creation has the span `create_ticket` with `ticket_id` ([LOG-20](../docs/rules/logging-and-observability.md), LOG-07). A suggestion job runs in the span `run_suggestion_job`, in the trace of the request that created its suggestion, whose trace ID the suggestion stores; inside it are `pseudonymize_message` with `pseudonym_count` and `call_ai_service` with `ai_service_operation`. `sendReply` has the spans `send_reply` and `save_decision`, `createEscalation` has `save_decision`, `getConsoleReport` has `build_report`, and `backend export-decisions` runs in `export_decisions`. The reads of `ai-service` (the KB version read of a first view, `getConsoleKbDocumentVersion`, and `getAdminVersions`) run in `call_ai_service` too. A failure marks the span of its request or command with the status and an exception event (LOG-22). Before a span leaves the process, every attribute outside an allow-list is dropped, an exception keeps only its type, and a status keeps only its code. A line that a library logs outside every span carries IDs of the process.

## Telemetry export

`TELEMETRY_EXPORTER` chooses whether spans, metrics, and log records leave the process, all three to the base URL `OTLP_ENDPOINT`, which each exporter extends with `/v1/traces`, `/v1/metrics`, or `/v1/logs` ([telemetry export design](../docs/design/telemetry-export-and-dashboards.md)):

- `none`, the default, exports nothing. Spans still give every request a trace ID.
- `otlp` exports to an `https` endpoint, such as Grafana Cloud. When the secret `OTLP_AUTHORIZATION_HEADER` is set, every export carries it as its `Authorization` header; `backend` refuses the header with any other exporter ([SEC-28](../docs/rules/security-and-privacy.md#transport-and-runtime)).
- `otlp_local` exports over plain HTTP, only to `otel-lgtm` or a loopback IP address such as `127.0.0.1`, for the local run with `--observability`.

Startup stops with `settings.invalid`, naming the setting and never its value, when an exporter has no endpoint, `otlp` has an endpoint that is not `https`, or `otlp_local` has another host. Each export waits at most `OTLP_EXPORT_TIMEOUT_MS`; a failure drops the batch and never reaches a request (LOG-02). The metric readings are exported every `OTLP_METRIC_EXPORT_INTERVAL_MS`. At shutdown, the tracer, meter, and logger providers are flushed and shut down in that order within one deadline of `OTLP_EXPORT_TIMEOUT_MS`, after which the rest is dropped. The resource of every signal holds only `service.name` and `service.version` (`BACKEND_BUILD_VERSION`), and no `OTEL_*` variable changes the resource, the endpoint, the `Authorization` header that the settings give, the temporality, or the intervals. OpenTelemetry Python still reads some `OTEL_*` variables that no argument turns off, such as the extra headers, the certificates, and the credential provider of the exporters, so startup also stops with `settings.invalid` when any `OTEL_*` variable is set, naming every such variable in sorted order and never its value. The one exception is `OTEL_SEMCONV_STABILITY_OPT_IN`, which `backend` sets itself to `http`.

The log records are the stdout lines, from `info` up, with the same fields after the same allow-list and redaction: the body is `message`, `trace_id` and `span_id` are the trace context of the record, and every other field is an attribute. Lines of the `opentelemetry` loggers stay on stdout. The stdout line is written first and synchronously; only the export runs in the background.

## Metrics

Each metric of [LOG-24](../docs/rules/logging-and-observability.md#metrics) that `backend` emits, with its attributes. A View keeps only these attributes, every other instrument is dropped, and exemplars are off ([`metrics_export.py`](app/platform/adapters/metrics_export.py)). Every metric of a feature is recorded after its transaction commits, where the matching event is recorded, so a rolled-back action records nothing.

| Metric | Unit | Attributes | Recorded when |
|---|---|---|---|
| `http.server.request.duration` | `s` | `http.request.method`, `http.route`, `http.response.status_code` | Every request, by the FastAPI instrumentation with the stable HTTP conventions |
| `supportiq.suggestion.duration` | `s` | `trigger`, `draft_status` | The draft part of a suggestion ends, `cancelled` included: from the creation of the suggestion |
| `supportiq.pipeline.step.duration` | `ms` | `step` (`analysis`, `llm`, `total`) | An `ai-service` response is stored, from its `step_latencies` |
| `supportiq.suggestion.outcomes` | `{suggestion}` | `draft_status` | The draft part of a suggestion ends |
| `supportiq.suggestion.reason_codes` | `{reason_code}` | `reason_code` | The same moment, once per AI reason code |
| `supportiq.llm.tokens` | `{token}` | `direction` | A draft response with `llm_usage` is stored |
| `supportiq.llm.cost` | `{micro-USD}` | — | The same moment |
| `supportiq.ai_service.unavailable` | `{event}` | — | `ai_service.call_failed` or `ai_service.contract_violated` is recorded |
| `supportiq.staff.decisions` | `{decision}` | `decision`, and `intent` when the decision has one | A staff decision is committed |
| `supportiq.staff.reason_codes` | `{reason_code}` | `decision`, `reason_code` | The same moment, once per staff reason code |
| `supportiq.ticket.handling.duration` | `s` | `mode` | A reply is sent for a ticket whose first view is no later than the reply |
| `supportiq.pseudonymization.outcomes` | `{message}` | `outcome` | Pseudonymization of a message ends |
| `supportiq.masking.applied` | `{mask}` | `type` | A draft response is stored, by its `mask_count_by_type`, zero included |
| `supportiq.suggestion_job.lease_expirations` | `{job}` | — | `suggestion_job.lease_expired` is recorded |

## Known limits

- `backend import-tickets` of the [backend ticket workflow design](../docs/design/backend-ticket-workflow.md#handling-modes-for-the-product-value-study) does not exist yet. The project lead postponed it on 2026-11-14 until the shared scenario sets of groups 2 and 5 and the protocol of the product-value study exist, because its file format depends on both ([design, Open questions](../docs/design/backend-ticket-workflow.md#open-questions)). Until then every ticket comes from the shop, with `default_handling_mode`.
- The LLM cost of a draft that is cancelled, for example by an intent correction while it runs, is not recorded. `backend` cancels its call to `ai-service`, so it never receives the `llm_usage` of that call, although the LLM may already have charged for it. The report and the export therefore undercount the LLM cost of NFR-10 by the calls that a newer suggestion superseded.
- Until step 9 of the [deploy guide, Setup order](../deploy/README.md#setup-order) is done, the Grafana Cloud stack does not exist and `TELEMETRY_EXPORTER` stays `none` on Render, so the deployed demo exports nothing ([ADR-0016, Telemetry on Grafana Cloud](../docs/decisions/0016-hosting-on-free-tiers.md#telemetry-on-grafana-cloud)).
- The OTLP exporters send with `requests`, through sessions that read nothing from the environment, so the proxy variables `HTTPS_PROXY`, `HTTP_PROXY`, `ALL_PROXY`, and `NO_PROXY`, the CA bundle variables `REQUESTS_CA_BUNDLE` and `CURL_CA_BUNDLE`, and a `.netrc` file have no effect on the export: it goes straight to `OTLP_ENDPOINT`, verified against the CA bundle of `certifi`, with only the `Authorization` header that the settings give. Startup does not check these variables, because they are not telemetry settings. A network that allows outbound traffic only through a proxy therefore cannot export.
- No detector is complete. The named-entity model found 1 of 12 addresses and 10 of 12 names in its trial ([design, Choice 1](../docs/design/backend-ticket-workflow.md#choice-1-the-named-entity-library)), so addresses and Vietnamese names now also have rule detectors, and a pre-send check stops a text with a residue of a value ([personal-data leak fixes design](../docs/design/personal-data-leak-fixes.md)). A value that every detector and the check miss still reaches `ai-service`; the measurement reports it against NFR-06.
- The pre-send check sends some tickets to manual handling although nothing was left, such as a placeholder inside a link or a quantity right before a name. The re-measurement counts these false stops ([design, Evaluation](../docs/design/personal-data-leak-fixes.md#evaluation)).
- The rules have known limits, which their tests state as they are. Place names that start or end with a family name become names, and family names off the list, and some written without diacritics, are not found ([design, Layer 1, names](../docs/design/personal-data-leak-fixes.md#layer-1-names)). Street names in lowercase, "To" and "Day" for "Tổ" and "Dãy" without diacritics, and abbreviations other than "Q.", "P.", and "TP." are not read, and some English words spelled as an address word, such as "2 Pho Bowls", become addresses ([design, Layer 1, addresses](../docs/design/personal-data-leak-fixes.md#layer-1-addresses)). A phone extension after a space, as in "0901 110 001 ext. 12", is not part of the value ([design, Layer 1, phone](../docs/design/personal-data-leak-fixes.md#layer-1-phone)).
- The order IDs of the seed have one zero more than those of the shared order file and the eval cases (`ORD-01001` for `ORD-1001`), and the seed keeps no payment data of that file ([ADR-0040](../docs/decisions/0040-shared-order-file-as-the-source-of-the-commerce-seed.md#negative)).
- Eight `pyright: ignore` comments remain in `tests/contract/`, on calls into Schemathesis, whose public types leave generics unparametrized ([PY-13](../docs/rules/python.md), #3).

## Tests

| Layer | Folder | What it proves |
|---|---|---|
| Unit | `tests/unit/` | Domain and application logic with a fake for every port, and the property that no sequence of role and status changes leaves no active manager or admin |
| Integration | `tests/integration/` | Privileges and triggers, idempotency, account changes, creations, and password changes under concurrency, seed and reset, and each flow over HTTP |
| Guardrails | `tests/integration/guardrails/` | The cases of [TEST-26](../docs/rules/testing.md) that apply here. `tests/contract/test_operations.py` and `tests/contract/test_permissions.py` hold the others |
| Trials | `tests/trials/` | The trial of the named-entity detector, which runs on demand, never in the test suite |
| Contract | `tests/contract/` | Schemathesis over every operation, one test for each documented status, and every operation against all four roles. `tests/contract/consumer/` reads every example of the `ai-service` contract through the client (CON-28) and needs no database |

Tests run in random order and in parallel. Time comes from a fake clock, and Hypothesis runs derandomized, so a run repeats exactly with the `--randomly-seed=<seed>` value that pytest prints. The contract tests read `../contracts/`, so they need the whole repository.

## Dependencies

Each direct dependency, with why it is here ([WF-27](../docs/rules/workflow.md#dependencies)). `uv.lock` pins every transitive dependency.

### Runtime

| Name | Version | License | Why |
|---|---|---|---|
| fastapi | 0.162.0 | MIT | The web framework ([ADR-0003](../docs/decisions/0003-tech-stack.md)) |
| httpx | 0.28.1 | BSD-3-Clause | The client of `ai-service`, created once at startup ([backend ticket workflow design](../docs/design/backend-ticket-workflow.md#the-ai-service-client)); the tests also use it over ASGI |
| pydantic | 2.14.3 | MIT | Contract models and validation (ADR-0003) |
| pydantic-core | 2.50.4 | MIT | `PydanticCustomError` in the validators of the settings, imported directly |
| pydantic-settings | 2.16.2 | MIT | Typed settings, validated at startup (ARCH-34, PY-43) |
| sqlalchemy (with the `asyncio` extra, which adds greenlet) | 2.0.57 | MIT | Persistence (ADR-0003). Not 2.1, which the OpenTelemetry instrumentation does not support yet |
| alembic | 1.20.1 | MIT | Migrations (ADR-0003) |
| spacy | 3.8.18 | MIT | The named-entity detector of pseudonymization ([ADR-0010](../docs/decisions/0010-pseudonymization-and-egress-control.md#detection), step 4; [design, Choice 1](../docs/design/backend-ticket-workflow.md#choice-1-the-named-entity-library)) |
| en-core-web-sm | 3.8.0 | MIT | The English pipeline of spaCy, installed from its release URL with the checksum in `uv.lock` ([ADR-0017](../docs/decisions/0017-named-entity-model-from-its-release-url.md)). The CI audit leaves it out, because pip-audit cannot audit a URL requirement |
| asyncpg | 0.32.0 | Apache-2.0 | The async PostgreSQL driver of SQLAlchemy, with a permissive license (WF-30) |
| argon2-cffi | 25.1.0 | MIT | Argon2id password hashes ([ADR-0009](../docs/decisions/0009-demo-accounts-and-cookie-sessions.md), statement 3) |
| starlette | 1.10.0 | BSD-3-Clause | The ASGI types and routing classes under FastAPI, imported directly by the middleware and the exception handler |
| uvicorn | 0.54.0 | BSD-3-Clause | The ASGI server that runs a replica. The standard library has none |
| opentelemetry-api | 1.45.2 | Apache-2.0 | Tracing, metrics, and logs ([ADR-0007](../docs/decisions/0007-observability-stack.md)) |
| opentelemetry-sdk | 1.45.2 | Apache-2.0 | The tracer, meter, and logger providers, their processors, readers, and Views (ADR-0007) |
| opentelemetry-exporter-otlp-proto-http | 1.45.2 | Apache-2.0 | OTLP export of traces, metrics, and logs (ADR-0007) |
| requests | 2.34.2 | Apache-2.0 | The HTTP client of the OTLP exporters, which take a `requests.Session`; imported directly to give each exporter a session that reads no proxy, CA bundle, or `.netrc` from the environment. The version that the exporter already required |
| opentelemetry-instrumentation-fastapi | 0.66b2 | Apache-2.0 | The server span and `http.server.request.duration` of each request (ADR-0007) |
| opentelemetry-instrumentation-sqlalchemy | 0.66b2 | Apache-2.0 | The database spans of each request (ADR-0007) |

These runtime dependencies have a license outside the list of WF-30, and the project lead accepted them:

- `certifi` (MPL-2.0), through `requests`, which `opentelemetry-exporter-otlp-proto-http` needs.
- `cffi` (MIT-0), through `argon2-cffi-bindings`.
- `greenlet` (MIT AND PSF-2.0), through `sqlalchemy[asyncio]`.
- `typing_extensions` (PSF-2.0), through `pydantic` and other packages.

These come through `spacy`, and their licenses were approved by the project lead on 2026-11-16 (WF-30):

- `numpy` (BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0), through `spacy`, `thinc`, and `blis`.
- `tqdm` (MPL-2.0 AND MIT), through `spacy`.

### Development

| Name | Version | License | Why |
|---|---|---|---|
| pytest | 9.2.0 | MIT | The test runner (ADR-0003) |
| pytest-xdist | 3.8.0 | MIT | Parallel runs (TEST-15) |
| pytest-randomly | 5.0.0 | MIT | Random order (TEST-15) |
| pytest-socket | 0.8.1 | MIT | Blocks the network in unit tests (TEST-16) |
| pytest-cov | 7.1.0 | MIT | Coverage from pytest (TEST-21) |
| coverage | 7.17.2 | Apache-2.0 | Branch coverage and its floors (TEST-21) |
| anyio | 4.16.0 | MIT | The pytest plugin of async tests |
| hypothesis | 6.170.15 | MPL-2.0 | Property-based tests (ADR-0003, TEST-13). Its license is outside the list of WF-30, and the project lead accepted it |
| schemathesis | 4.33.1 | MIT | Contract tests (ADR-0003, CON-27) |
| datamodel-code-generator | 0.90.0 | MIT | Generates the models from the contract (ADR-0003, CON-25) |
| ruff | 0.17.4 | MIT | Format and lint (ADR-0003) |
| pyright (with the `nodejs` extra) | 1.1.414 | MIT | Strict types (ADR-0003) |
| import-linter | 2.16 | BSD-2-Clause | Layer and feature boundaries (ADR-0003, ARCH-11) |
| pip-audit | 2.10.1 | Apache-2.0 | Dependency vulnerabilities ([rules](../docs/rules/README.md#enforcement)) |

These development dependencies have a license outside the list of WF-30, and the project lead accepted them:

- `defusedxml` (PSF-2.0), through `py-serializable`, which `pip-audit` needs.
- `hypothesis` (MPL-2.0), a direct dependency.
- `pathspec` (MPL-2.0), through `black`, which `datamodel-code-generator` needs.

The build backend is `uv_build`, from the same release as uv (MIT or Apache-2.0).
