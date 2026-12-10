# Logging and observability rules

> **Status:** Active · **Owner:** team · **Last reviewed:** 2026-12-10

Telemetry that is easy to read, collected in one place, and viewed on one screen. It must trace any ticket across components, help reconstruct any suggestion (FR-07), and measure latency, cost, and product value, without carrying confidential data. The stack is defined in [ADR-0007](../decisions/0007-observability-stack.md).

## Goals

1. **One place.** Logs, traces, and metrics from every server component go to the same observability stack.
2. **One screen.** Grafana shows all three signals, linked by trace ID.
3. **Readable.** A developer understands what happened to a ticket from its trace and its log lines alone.
4. **Private.** Telemetry never contains confidential or secret data.

```mermaid
flowchart LR
    BE["backend"] -->|"OTLP: logs, traces, metrics"| COL["OpenTelemetry collector"]
    AI["ai-service"] -->|"OTLP: logs, traces, metrics"| COL
    BE -.->|"JSON lines on stdout"| OUT["Container output"]
    AI -.->|"JSON lines on stdout"| OUT
    COL --> STORE[("Log, trace, and metric stores")]
    STORE --> GRAF["Grafana: one screen"]
```

## Setup

**LOG-01.** `backend` and `ai-service` are instrumented with OpenTelemetry and export logs, traces, and metrics over OTLP to the collector address in settings.

**LOG-02.** Each component also writes its logs to stdout as JSON lines, so logs remain available when the collector is down. A telemetry export failure never fails a request.

**LOG-03.** Each component configures logging and telemetry only in its setup modules in `platform/adapters/`, such as `logging_setup.py` and `telemetry.py`. They configure format, redaction, and export, and may be split to respect the module size limit ([CODE-19](code.md#modules-and-classes)). No other code configures logging.

**LOG-04.** `frontend` does not export telemetry in v1. Traces start at the `backend` HTTP entry point. `backend` returns the trace ID in Problem Details responses (`trace_id` extension member) and stores it with each suggestion, so the UI can show it ([UI-35](ui.md#developer-views)).

## Correlation

**LOG-05.** Trace context propagates in the W3C `traceparent` header on every HTTP call between components, through the HTTP server and client instrumentation.

**LOG-06.** Every log record carries `trace_id` and `span_id`. Work outside a request (startup, scheduled jobs) starts its own span.

**LOG-07.** Business identifiers (`ticket_id`, `suggestion_id`, `decision_id`) are attributes on spans and log records, never embedded in the message text, so they are searchable.

**LOG-08.** Correlation never relies on free text or timestamps.

## Log record schema

**LOG-09.** Every log record has these fields, with these exact names, in every component:

| Field | Type | Meaning |
|---|---|---|
| `timestamp` | RFC 3339, UTC | When the event happened |
| `level` | `debug`, `info`, `warning`, `error` | Severity ([Levels](#levels)) |
| `service` | string | `backend` or `ai-service` |
| `event` | string | Stable event name from the event catalog |
| `message` | string | One short, human-readable sentence |
| `trace_id`, `span_id` | string | Trace context |
| `ticket_id` | string, optional | The ticket concerned |
| `reason_code` | string, optional | The reason code, when relevant |
| `duration_ms` | integer, optional | Duration of the operation |
| `error_type` | string, optional | Domain error type name |
| `release_id`, `model_version`, `kb_version`, `prompt_version` | string, optional | Versions involved |

**LOG-10.** Additional attributes are allowed only from an allow-list kept in the setup modules (LOG-03). Attribute values are scalars (string, number, boolean). Logging whole objects, dictionaries, request bodies, or response bodies is forbidden.

## Event names

**LOG-11.** Every event has a stable name made of `lower_snake_case` segments: `<area>.<past_tense_verb>`, for example `ticket.created`, `draft.abstained`, `ai_service.call_failed`.

**LOG-12.** Event names are constants defined once per component in an event catalog module and listed in the component README. Ad-hoc event names are forbidden.

**LOG-13.** Renaming or removing an event updates every dashboard and alert that uses it in the same PR.

## Messages

**LOG-14.** A message is one sentence that starts with a capital letter, has no trailing period, states the outcome, and contains no variable data. Variable data goes in attributes.

```text
Good: event=draft.abstained message="Draft abstained because no valid document was found" reason_code=no_valid_document
Bad:  message="error!!!"
Bad:  message="draft failed for ticket 123, msg='where is my order...'"
```

## Levels

**LOG-15.** Levels have exactly these meanings:

| Level | Use when | Example |
|---|---|---|
| `error` | A defect or an unhandled failure that needs a developer | Unexpected exception; model artifact failed to load |
| `warning` | Degraded but handled; the system behaved safely | `ai-service` timed out and the ticket moved to manual handling; LLM circuit breaker opened |
| `info` | A normal business or lifecycle event | Ticket created; draft generated; decision recorded |
| `debug` | Developer detail; off by default in shared environments | Retrieval scores per candidate |

**LOG-16.** Business outcomes such as abstention or escalation are `info`. They are correct behavior, not failures.

**LOG-17.** Each failure is logged once, where it is handled ([ERR-05](errors-and-reliability.md#handling-rules)).

**LOG-18.** No log line per element of a large collection. Log a summary with counts instead.

## Required events

**LOG-19.** At minimum, components emit these events:

| Component | Events |
|---|---|
| Both | `startup.completed`, `settings.loaded`, `settings.invalid`, `shutdown.started` |
| `backend` | `ticket.created`, `suggestion_job.claimed`, `suggestion_job.lease_expired`, `pseudonymization.failed`, `pseudonym.restore_failed`, `ai_service.called`, `ai_service.call_failed`, `suggestion.part_cancelled`, `ticket.manual_handling_started`, `intent.overridden`, `decision.recorded`, `reply.sent`, `account.role_changed`, `account.status_changed`, `permission.denied` |
| `ai-service` | `release.loaded`, `model.loaded`, `kb.loaded`, `analysis.completed`, `draft.generated`, `draft.abstained`, `escalation.recommended`, `personal_data.masked`, `llm.call_failed`, `grounding.check_failed` |

The full event list of each flow is in its design doc, for example the [contracts v1 design](../design/contracts-v1.md#observability).

## Traces

**LOG-20.** There is one span per pipeline step and per external call. Span names are low-cardinality `snake_case` operations:

- `backend`: `create_ticket`, `run_suggestion_job`, `pseudonymize_message`, `call_ai_service`, `save_decision`, `send_reply`, `build_report`;
- `ai-service`: `classify_intent`, `retrieve_documents`, `filter_valid_documents`, `rerank_documents`, `route_ticket`, `mask_personal_data`, `generate_draft`, `check_placeholders`, `check_grounding`, and, for the runtime judge of [ADR-0038](../decisions/0038-ai-service-changes-with-the-fit3-v19-release.md), `judge_draft` and `regenerate_draft` ([ADR-0039](../decisions/0039-telemetry-export-from-ai-service.md#content)).

HTTP and database spans come from auto-instrumentation.

**LOG-21.** Spans carry the `release_id` and asset versions, counts (`candidate_count`, `citation_count`, `pseudonym_count`, `mask_count`), the outcome status, and reason codes. Counts of placeholders are allowed; their values and the original values behind them are not. `generate_draft` carries token usage using the OpenTelemetry generative AI conventions (`gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`) and the estimated cost in integer micro-dollars (`supportiq.llm.cost_micro_usd`).

**LOG-22.** A failure is recorded on its span (error status and exception event) in addition to its single log line.

## Metrics

**LOG-23.** Metric names follow OpenTelemetry semantic conventions where one exists, for example `http.server.request.duration`. Custom metrics are named `supportiq.<area>.<name>` and declare their unit.

**LOG-24.** Required metrics:

| Metric | Type | Unit | Attributes |
|---|---|---|---|
| `http.server.request.duration` | Histogram | `s` | route, method, status code |
| `supportiq.suggestion.duration` | Histogram | `s` | trigger, draft status |
| `supportiq.pipeline.step.duration` | Histogram | `ms` | step |
| `supportiq.suggestion.outcomes` | Counter | `{suggestion}` | status |
| `supportiq.suggestion.reason_codes` | Counter | `{reason_code}` | reason code |
| `supportiq.llm.tokens` | Counter | `{token}` | direction (`input`, `output`) |
| `supportiq.llm.cost` | Counter | micro-USD | — |
| `supportiq.ai_service.unavailable` | Counter | `{event}` | — |
| `supportiq.staff.decisions` | Counter | `{decision}` | decision, intent (absent when the decision has none) |
| `supportiq.staff.reason_codes` | Counter | `{reason_code}` | decision, reason code |
| `supportiq.ticket.handling.duration` | Histogram | `s` | mode (`assisted`, `manual`) |
| `supportiq.pseudonymization.outcomes` | Counter | `{message}` | outcome (`succeeded`, `failed`) |
| `supportiq.masking.applied` | Counter | `{mask}` | type (`email`, `phone`, `card`) |
| `supportiq.suggestion_job.lease_expirations` | Counter | `{job}` | — |

A count that can carry several reason codes has two metrics: one data point per suggestion or decision, and one per reason code, so a sum by status counts each suggestion once, as the report of FR-10 does. Each metric has one emitter ([telemetry export design, Metrics](../design/telemetry-export-and-dashboards.md#metrics)).

**LOG-25.** Metric attributes have low cardinality. Identifiers (`ticket_id`, `trace_id`) and free text are forbidden as metric attributes.

## Dashboards

**LOG-26.** Dashboards are provisioned from JSON files in the repository (dashboards as code). A dashboard changed in the UI is exported and committed in the same PR.

**LOG-27.** Required dashboards:

| Dashboard | Shows |
|---|---|
| System overview | End-to-end p50 and p95 against the 12 s target, error rate, cost per request, readiness of each component |
| AI pipeline | Latency per step, suggestion outcomes by status and reason code, abstention and escalation rates, LLM tokens and cost, pseudonymization failures, masks applied, job lease expirations |
| Staff outcomes | Approve, edit, reject, and escalate rates by intent; handling time assisted versus manual |
| Ticket trace | Search by ticket ID or trace ID; the full trace with its linked log lines |

**LOG-28.** Every panel states its unit. Target lines on panels come from the [requirements](../product/requirements.md#5-quality-requirements).

## Privacy in telemetry

**LOG-29.** Telemetry MUST NOT contain Confidential or Secret data ([data classification](security-and-privacy.md#data-classification)): no customer message text (raw or pseudonymized), draft text, reply text, staff note text, names, emails, phone numbers, addresses, order IDs, the original values behind pseudonyms, payment data, credentials, or session tokens.

**LOG-30.** The setup modules drop attributes that are not allow-listed and mask known personal-data patterns. A test sends confidential samples through the logger and asserts they never appear in the output ([TEST-26](testing.md#guardrail-tests)).

**LOG-31.** Prompt and completion capture is off by default. It may be enabled only in a local environment, only with synthetic data, only inside `ai-service`, and only to a git-ignored local file. It is never exported to the collector.

## Alerts and retention

**LOG-32.** Alerts are actionable: they name the slice, the threshold, the affected decision, the owner, and the first action. In the prototype, alerts are dashboard thresholds; nobody is paged.

**LOG-33.** Telemetry is disposable. Evaluation data comes from `backend` decision records and evaluation runs, never from logs. Reports for managers (FR-10) come from `backend` records through the console ([contracts v1 design](../design/contracts-v1.md#reports-fr-10)), never from telemetry. Dashboards are views for developers and operations only.
