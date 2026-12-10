# Design: Telemetry export and dashboards

- **Status:** In review
- **Owner:** Project lead
- **Reviewers:** Project lead; FatPandaC8, the second approver for the telemetry redaction ([SEC-35](../rules/security-and-privacy.md#security-review)); the owners of `backend`, `ai-service`, and `deploy/`
- **Last reviewed:** 2026-12-10
- **Related:** FR-07, FR-10, NFR-08, NFR-10, NFR-11; [ADR-0007](../decisions/0007-observability-stack.md), [ADR-0016](../decisions/0016-hosting-on-free-tiers.md#telemetry-on-grafana-cloud), [ADR-0039](../decisions/0039-telemetry-export-from-ai-service.md), [ADR-0038](../decisions/0038-ai-service-changes-with-the-fit3-v19-release.md), [developer observability design](developer-observability.md); [logging and observability rules](../rules/logging-and-observability.md); [#2](https://github.com/ml-system-design-nhom-5/SupportIQ/issues/2), [#27](https://github.com/ml-system-design-nhom-5/SupportIQ/issues/27)

## Summary

Today only the traces of `backend` leave a process, the local run is the only place that receives them, and no dashboard exists. This design completes the telemetry of [ADR-0007](../decisions/0007-observability-stack.md) as one goal, built in parallel streams. It names two phases only because phase B also needs [ADR-0039](../decisions/0039-telemetry-export-from-ai-service.md). Phase A, which needs no new decision: `backend` exports metrics and logs next to its traces, emits every metric of [LOG-24](../rules/logging-and-observability.md#metrics) from data it already holds, and six dashboards, the four of [LOG-27](../rules/logging-and-observability.md#dashboards) and one per component, become files in the repository, loaded into the local Grafana and imported into Grafana Cloud, with System overview as the home screen. Phase B, only after [ADR-0039](../decisions/0039-telemetry-export-from-ai-service.md) is Accepted: `ai-service` exports the spans of its pipeline steps, its own step metrics, and its logs. Developers get one Grafana screen for both the local run and the deployed demo; managers keep the report of FR-10, which never reads telemetry ([LOG-33](../rules/logging-and-observability.md#alerts-and-retention)).

**Revision of 2026-12-03, decided by the project lead:** the readiness of `ai-service` on System overview counts suggestions, not failed calls. It is the share of suggestions, without `cancelled`, whose draft part did not end `unavailable` with the reason code `ai_service_unavailable`, from `supportiq.suggestion.reason_codes` over `supportiq.suggestion.outcomes`. A suggestion counts once, however many of its calls to `ai-service` failed and were retried. A job that runs out of attempts also ends its draft part `unavailable` with `ai_service_unavailable`, so it counts as not ready too. The local run showed that `supportiq.ai_service.unavailable` counts every retried call, so the first formula showed a share below the real one. The project lead approved this revision on 2026-12-03. The first formula is kept under [Alternatives considered](#alternatives-considered).

**Revision of 2026-12-10, for the dashboards on Grafana Cloud:** every data source variable carries a regex that keeps only the stack's own data source on Grafana Cloud, and `dashboards-check` checks it (statement 5 of [Dashboards](#dashboards)). On the stack, the Logs variable picked the Loki data source of the alert state history, the first by name, so the log panels of Backend, ai-service, and Ticket trace showed no data. The variables without a regex are kept under [Alternatives considered](#alternatives-considered).

## Goals and non-goals

### Goals

- `backend` exports traces, metrics, and logs over OTLP to one destination, with the redaction of LOG-29 and LOG-30 on every signal.
- Every metric of LOG-24 exists, and each one is emitted by exactly one component, so no dashboard counts an event twice.
- One home screen and one dashboard per topic, all in one Grafana folder: the four dashboards of LOG-27 and one per component are JSON files in the repository, every panel states its unit, and the target lines come from the requirements (LOG-26, LOG-28).
- The local run with `--observability` loads the dashboards and gives `frontend` the Grafana links of dev mode.
- The deployed demo sends the same telemetry to Grafana Cloud once the stack exists ([deploy guide, Setup order](../../deploy/README.md#setup-order), step 9).
- Phase B: one trace shows the pipeline steps of `ai-service` with its log lines (LOG-01, LOG-20 to LOG-22, #27).

### Non-goals

- A monitoring screen inside SupportIQ. Grafana is the one screen (ADR-0007), the admin area only links to it in dev mode ([admin UI design](admin-ui.md#developer-details-in-the-admin-area)), and an admin never sees ticket data ([ADR-0012](../decisions/0012-roles-v1.md)).
- Changing the report of FR-10 or computing it from telemetry.
- Telemetry from `frontend` ([LOG-04](../rules/logging-and-observability.md#setup)).
- One dashboard per HTTP route. The Backend and ai-service dashboards filter by a route variable instead.
- Alerting that notifies a person. Alerts stay thresholds on panels ([LOG-32](../rules/logging-and-observability.md#alerts-and-retention)).
- An OpenTelemetry collector between the components and Grafana Cloud ([ADR-0016](../decisions/0016-hosting-on-free-tiers.md#telemetry-on-grafana-cloud), statement 1).

## Background

- `backend` exports traces with `TRACE_EXPORTER=otlp` to `OTLP_TRACES_ENDPOINT`. A span processor drops every attribute outside `ALLOWED_SPAN_ATTRIBUTES`, keeps only `exception.type` on exception events, and keeps only the code of a span status ([`telemetry.py`](../../backend/app/platform/adapters/telemetry.py)). Its logs are redacted JSON lines on stdout ([`logging_setup.py`](../../backend/app/platform/adapters/logging_setup.py)). It exports no metric and no log ([`backend` README, Known limits](../../backend/README.md#known-limits)).
- `ai-service` exports nothing. Its egress module allows only the Gemini host ([ADR-0010](../decisions/0010-pseudonymization-and-egress-control.md#egress-control), [ADR-0018](../decisions/0018-hosting-of-ai-service-on-modal.md#egress)); ADR-0039 proposes a telemetry host next to it.
- `backend` already receives from `ai-service`, in the fields of the `ai-service` contract, the data that most metrics need: `step_latencies` (`analysis_ms`, `llm_ms`, `total_ms`), `llm_usage` (input and output tokens, cost in micro-USD), and `mask_count_by_type` (`email`, `phone`, `card`) ([`ai-service.openapi.yaml`](../../contracts/ai-service.openapi.yaml)). It stores them with each suggestion part.
- The local run starts `grafana/otel-lgtm:0.41.0` with `--observability`, and `backend` sends its traces to `http://otel-lgtm:4318/v1/traces` ([local run design, Observability profile](local-run.md#observability-profile)).
- Grafana Cloud is not set up yet ([deploy guide](../../deploy/README.md)). Its free tier allows 10,000 active metric series, 50 GB of logs and 50 GB of traces per month, and 14 days of retention ([ADR-0016, Platforms](../decisions/0016-hosting-on-free-tiers.md#platforms)).
- The FastAPI instrumentation 0.66b2 in `backend` follows the old HTTP conventions unless `OTEL_SEMCONV_STABILITY_OPT_IN` contains `http` (`opentelemetry/instrumentation/_semconv.py`). Under the old conventions it emits `http.server.duration` in milliseconds, not the `http.server.request.duration` in seconds that LOG-24 names.
- The logs API and SDK of OpenTelemetry Python 1.45.2 live in the modules `opentelemetry._logs` and `opentelemetry.sdk._logs`, and the OTLP/HTTP log exporter in `opentelemetry.exporter.otlp.proto.http._log_exporter`. Their names start with an underscore because the project has not declared them stable. Its changelog states that stabilizing the log signal "would require making deprecations and breaking changes"; the newest release, 1.45.3 of 2026-12-01, keeps them as they are ([OpenTelemetry Python changelog](https://github.com/open-telemetry/opentelemetry-python/blob/main/CHANGELOG.md), read on 2026-12-02).

## Design

### Components and responsibilities

| Component | Phase | Responsibility |
|---|---|---|
| `backend` | A | Exports traces, metrics, and logs. Emits every metric of LOG-24 except the step metrics of `ai-service`. Redacts every signal in its one telemetry setup module (LOG-03) |
| `ai-service` | B | Exports the spans of LOG-20, its logs, and its own `http.server.request.duration` and `supportiq.pipeline.step.duration`, through its egress module (ADR-0039) |
| `deploy/observability/` | A | The six dashboard files, the provisioning file of the local Grafana, and the check of the dashboard files |
| `deploy/local/` | A | Loads the dashboards into `otel-lgtm`, passes the new settings, and gives `frontend` the Grafana links |
| `frontend` | A | No code change. The settings `VITE_GRAFANA_TRACE_URL`, `VITE_GRAFANA_SYSTEM_OVERVIEW_URL`, and `VITE_GRAFANA_AI_PIPELINE_URL` exist and are tested ([console UI design](console-ui.md#frontend-settings), [admin UI design](admin-ui.md#developer-details-in-the-admin-area)) |
| Grafana Cloud | A | One stack receives the telemetry of the deployed demo; the dashboards are imported in its interface |

### Flow

```mermaid
flowchart LR
    subgraph BE["backend"]
        FEAT["Feature code<br/>(after each commit)"] -->|"typed metric calls"| MET["Metrics port"]
        FEAT -->|"events"| LOGS["Logging setup:<br/>allow-list and redaction"]
        FEAT -->|"steps"| TR["Step tracer"]
        HTTP["FastAPI instrumentation"] -->|"request duration"| MET
        MET -->|"readings, attribute views"| MR["Periodic metric reader"]
        LOGS -->|"JSON line"| OUT["stdout"]
        LOGS -->|"same redacted fields"| LR["Batch log processor"]
        TR -->|"finished spans"| SR["Redacting span processor"]
    end
    MR -->|"OTLP/HTTP /v1/metrics"| DEST["Telemetry destination:<br/>otel-lgtm or Grafana Cloud"]
    LR -->|"OTLP/HTTP /v1/logs"| DEST
    SR -->|"OTLP/HTTP /v1/traces"| DEST
    AI["ai-service (phase B)"] -->|"spans, step metrics, and logs,<br/>through its egress module"| DEST
    DEST -->|"PromQL, LogQL, TraceQL"| DASH["Six dashboards,<br/>System overview as home"]
    MR -.->|"destination down, slow, or over a limit:<br/>batch dropped after the timeout"| DROP["Dropped; requests unaffected"]
    LR -.->|"same"| DROP
    SR -.->|"same"| DROP
    CFG["Settings at startup"] -.->|"otlp without endpoint, or authorization<br/>header without https: settings.invalid"| STOP["backend does not start"]
```

1. Feature code calls the metrics port after its transaction commits, at the same place where it records the matching event, so a rolled-back action records nothing.
2. The FastAPI instrumentation records `http.server.request.duration` for every request.
3. A periodic metric reader collects the readings and exports them every `OTLP_METRIC_EXPORT_INTERVAL_MS`. Views keep only the attributes of [Metrics](#metrics).
4. The logging setup builds each record once, with the fields of LOG-09 after the allow-list and the redaction. It writes the JSON line to stdout and passes the same fields to a batch log processor.
5. The redacting span processor passes finished spans to the trace exporter, as today.
6. The three exporters send OTLP/HTTP with protobuf to the destination, each with the export timeout. A failure drops the batch and never reaches a request (LOG-02).
7. Grafana reads the three stores, and the six dashboards query them.

### Settings of `backend`

The settings of one signal become the settings of all three. Grafana Cloud has no settings on Render yet, so the rename moves no deployed value.

| Setting | Values and default | Replaces |
|---|---|---|
| `TELEMETRY_EXPORTER` | `none` (default): spans, metrics, and logs stay in the process; `otlp`: all three are exported to an `https` endpoint; `otlp_local`: all three are exported over plain HTTP to `otel-lgtm` or a loopback address, for the local run only ([SEC-28](../rules/security-and-privacy.md#transport-and-runtime)) | `TRACE_EXPORTER` |
| `OTLP_ENDPOINT` | The base URL. Each exporter adds the path of its signal: `/v1/traces`, `/v1/metrics`, `/v1/logs`. Required unless `TELEMETRY_EXPORTER` is `none` | `OTLP_TRACES_ENDPOINT`, which held the full traces URL |
| `OTLP_AUTHORIZATION_HEADER` | Secret; unchanged, sent by all three exporters. Refused at startup unless `TELEMETRY_EXPORTER` is `otlp` | — |
| `OTLP_EXPORT_TIMEOUT_MS` | Unchanged, 10,000 by default, for each export of each signal | — |
| `OTLP_METRIC_EXPORT_INTERVAL_MS` | New, 60,000 by default: one data point per series per minute | — |

The local run sets `TELEMETRY_EXPORTER=otlp_local` and `OTLP_ENDPOINT=http://otel-lgtm:4318` with `--observability`; nothing else sets `otlp_local`. The deployed demo sets `TELEMETRY_EXPORTER=otlp` and `OTLP_ENDPOINT` to the OTLP endpoint of the stack without a signal path, such as `https://otlp-gateway-<region>.grafana.net/otlp`. Startup stops with `settings.invalid` when `otlp` has an endpoint that is not `https`, or when `otlp_local` has a host other than `otel-lgtm` or a loopback address.

In both components, the resource of spans, metrics, and log records is built from fixed values (`service.name` and the service version), and the SDK reads no `OTEL_*` variable from the environment, neither `OTEL_RESOURCE_ATTRIBUTES` and `OTEL_SERVICE_NAME` nor an exporter setting ([ADR-0039, Instrumentation and dependencies](../decisions/0039-telemetry-export-from-ai-service.md#instrumentation-and-dependencies)).

### Metrics

Each metric has one emitter. `backend` emits every metric that it can build from its own records or from the fields of the `ai-service` contract; in phase B, `ai-service` adds only the metrics about its own steps.

| Metric | Type, unit | Attributes | Emitter | Recorded when |
|---|---|---|---|---|
| `http.server.request.duration` | Histogram, `s` | `http.request.method`, `http.route`, `http.response.status_code` | `backend` (A), `ai-service` (B) | Each request, by the FastAPI instrumentation |
| `supportiq.suggestion.duration` | Histogram, `s` | `trigger`, `draft_status` | `backend` | The draft part of a suggestion ends: from the creation of the suggestion to that moment |
| `supportiq.pipeline.step.duration` | Histogram, `ms` | `step` | `backend` (A): `analysis`, `llm`, `total`, from `step_latencies`. `ai-service` (B): the step names of LOG-20 | `backend`: an `ai-service` response is stored. `ai-service`: a step span ends |
| `supportiq.suggestion.outcomes` | Counter, `{suggestion}` | `draft_status` | `backend` | The draft part of a suggestion ends, `cancelled` included |
| `supportiq.suggestion.reason_codes` | Counter, `{reason_code}` | `reason_code` | `backend` | The same moment, once per AI reason code of the draft part |
| `supportiq.llm.tokens` | Counter, `{token}` | `direction` (`input`, `output`) | `backend` | A draft response with `llm_usage` is stored |
| `supportiq.llm.cost` | Counter, micro-USD | — | `backend` | The same moment |
| `supportiq.ai_service.unavailable` | Counter, `{event}` | — | `backend` | A call to `ai-service` fails, where `ai_service.call_failed` or `ai_service.contract_violated` is recorded |
| `supportiq.staff.decisions` | Counter, `{decision}` | `decision`, `intent` | `backend` | A staff decision is committed |
| `supportiq.staff.reason_codes` | Counter, `{reason_code}` | `decision`, `reason_code` | `backend` | The same moment, once per staff reason code |
| `supportiq.ticket.handling.duration` | Histogram, `s` | `mode` (`assisted`, `manual`) | `backend` | A reply is sent, for a ticket whose first view is no later than the reply, as the report counts it |
| `supportiq.pseudonymization.outcomes` | Counter, `{message}` | `outcome` (`succeeded`, `failed`) | `backend` | Pseudonymization of a message ends |
| `supportiq.masking.applied` | Counter, `{mask}` | `type` (`email`, `phone`, `card`) | `backend` | A draft response is stored, by the counts of `mask_count_by_type` |
| `supportiq.suggestion_job.lease_expirations` | Counter, `{job}` | — | `backend` | Where `suggestion_job.lease_expired` is recorded |

Rules of this table:

1. Every attribute value comes from an enumeration in code: HTTP methods, route templates, status codes, suggestion triggers, draft statuses, AI and staff reason codes, decision types, the 46 intents, handling modes, and step names ([LOG-25](../rules/logging-and-observability.md#metrics)). No identifier and no text is an attribute.
2. A View of each metric keeps only the attributes of the table, so an attribute that the instrumentation adds, such as `server.address`, is dropped before export.
3. A count that can carry several reason codes is split in two metrics: one data point per suggestion or per decision, and one per reason code. A sum by status then counts each suggestion once, as the report does with `by_draft_status` and `by_reason_code` ([contracts v1 design, Reports](contracts-v1.md#reports-fr-10)).
4. The buckets of `supportiq.suggestion.duration` include 4 s and 12 s, the targets of NFR-08, so the panels compare p50 and p95 with the targets without interpolation across a target.
5. The metrics port has one typed method per metric, as `StepTracer` has one per span attribute. Its OpenTelemetry adapter lives in the telemetry setup module. With `TELEMETRY_EXPORTER=none`, the meter provider has no reader, so no reading leaves the process. The FastAPI instrumentation receives the same meter provider as the tracer provider of today.
6. The telemetry setup module opts in to the stable HTTP conventions before it instruments the application, so the instrumentation emits `http.server.request.duration` in seconds. A test asserts the name and the unit.

This changes LOG-24 in four places, in the same PR as the code ([RULE-06](../rules/README.md#changing-a-rule)): `supportiq.suggestion.outcomes` and `supportiq.staff.decisions` lose the attribute "reason code", which moves to the new `supportiq.suggestion.reason_codes` and `supportiq.staff.reason_codes`; `supportiq.staff.decisions` gains `intent`, which the Staff outcomes dashboard needs; and `supportiq.suggestion.duration` is new, for the end-to-end latency of the System overview.

### Logs of `backend`

1. Only the records that the logging setup already writes are exported, with the same fields after the same allow-list and redaction. No path exports a record that stdout would not show.
2. The record body is the `message` of LOG-14; every other field becomes an attribute, and `trace_id` and `span_id` become the trace context of the record, so Grafana links each log line to its trace.
3. Records at `info` and above are exported. `debug` stays off in shared environments ([LOG-15](../rules/logging-and-observability.md#levels)).
4. Records of the loggers under `opentelemetry` are written to stdout only. An export failure then cannot produce log records that are exported and fail again.

### Shutdown

Render stops the free instance of `backend` after 15 minutes without traffic, unless the keep-alive reaches it ([ADR-0016](../decisions/0016-hosting-on-free-tiers.md#backend-on-render)), and Modal stops an idle container of `ai-service` after 20 minutes ([ADR-0018, Platform and scaling](../decisions/0018-hosting-of-ai-service-on-modal.md#platform-and-scaling)). Metrics wait up to one export interval in the process, so a stop without a flush would lose up to 60 s of readings, and the spans and log records of the last batch.

1. At the end of the lifespan, after its existing shutdown steps, the composition root flushes and shuts down the tracer, meter, and logger providers, in that order.
2. The three flushes share one deadline of `OTLP_EXPORT_TIMEOUT_MS`. When it passes, the rest is dropped and the shutdown continues; a flush never keeps the process alive.
3. With `TELEMETRY_EXPORTER=none`, nothing is flushed.
4. Phase B applies the same steps to `ai-service`.
5. Writing the stdout line stays synchronous, as today; only the export runs in the background, in the batch log record processor. A slow or unavailable destination therefore never delays a request, and a crash loses at most the records not yet exported, never a stdout line. An asynchronous stdout writer was not chosen: it would lose the last lines before a crash, which are the ones that explain it.
6. The log modules of OpenTelemetry Python are not declared stable ([Background](#background)). Only the telemetry setup module imports them, and the versions stay pinned at 1.45.x. An upgrade of OpenTelemetry Python is a PR of its own. If pyright reports these imports as private usage, each import gets an inline suppression with its reason ([RULE-04](../rules/README.md#suppressions)).

### Dashboards

One home screen and one dashboard per topic:

```mermaid
flowchart TD
    HOME["System overview<br/>(home screen)"] -->|"link tile"| AIP["AI pipeline"]
    HOME -->|"link tile"| STO["Staff outcomes"]
    HOME -->|"link tile"| TT["Ticket trace"]
    HOME -->|"link tile"| BE["Backend"]
    HOME -->|"link tile"| AIS["ai-service"]
    AIP -->|"links bar: every dashboard<br/>of the folder SupportIQ"| HOME
    BE -->|"a trace ID of a slow or failed request"| TT
    AIS -->|"a trace ID of a slow or failed request"| TT
```

1. The six dashboards are in one Grafana folder, "SupportIQ". Every dashboard carries the tag `supportiq` and a links bar of the dashboards with that tag, so each screen reaches every other.
2. System overview is the home screen: the home dashboard of the local Grafana, set by the provisioning of the local run, and of the Grafana Cloud stack, set by an Editor in the preferences of the organization. Its first row holds one tile per other dashboard.
3. The Backend and ai-service dashboards have a variable `route`, filled from the values of `http.route`, so one dashboard covers every route of its component. No dashboard exists per route.
4. The files are `deploy/observability/dashboards/system-overview.json`, `ai-pipeline.json`, `staff-outcomes.json`, `ticket-trace.json`, `backend.json`, and `ai-service.json`. Each dashboard has a fixed UID, `supportiq-` followed by the file name without `.json`, so links stay valid after an import.
5. Data sources are dashboard variables of type data source, chosen by type (Prometheus, Loki, Tempo), so one file works in `otel-lgtm` and in Grafana Cloud without editing. Each variable carries the regex of its type, `/^(?!grafanacloud-)|-logs$/`, `-prom$`, or `-traces$` in the same form: it keeps every data source outside Grafana Cloud and, on Grafana Cloud, only the stack's own data source `grafanacloud-<stack>-logs`, `-prom`, or `-traces`. Grafana Cloud adds other data sources of the same types, such as the Loki data source of the alert state history, and a variable without the regex picks the first one by name. `dashboards-check` fails on a data source variable without the regex of its type ([repository checks](../guides/repository-checks.md#what-runs-where)).

| Dashboard | Panels | Source | Unit | Target line |
|---|---|---|---|---|
| System overview | End-to-end p50 and p95 for suggestions triggered by `ticket_created`, without `cancelled` | `supportiq.suggestion.duration` | s | 4 s (p50), 12 s (p95), NFR-08 |
| | HTTP error rate: share of `5xx` responses of `backend` | `http.server.request.duration` | % | 1 %, NFR-08 |
| | AI error rate: share of draft parts `unavailable` or `llm_unavailable` | `supportiq.suggestion.outcomes` | % | — |
| | LLM cost per suggestion | `supportiq.llm.cost` over `supportiq.suggestion.outcomes` without `cancelled` | USD | — (NFR-10 asks for a measurement only) |
| | Readiness: share of `/health/ready` answers that succeed, for `backend`; for `ai-service`, share of suggestions, without `cancelled`, whose draft part did not end `unavailable` with `ai_service_unavailable`, jobs that ran out of attempts included; `frontend` shown as "not measured" (LOG-04) | `http.server.request.duration`; `supportiq.suggestion.reason_codes` over `supportiq.suggestion.outcomes` | % | — |
| AI pipeline | Latency per step, p50 and p95 | `supportiq.pipeline.step.duration` | ms | — |
| | Outcomes by draft status; reason codes | `supportiq.suggestion.outcomes`, `supportiq.suggestion.reason_codes` | {suggestion}, {reason_code} | — |
| | Abstention rate and escalation rate: `abstained` and `escalation_recommended` among completed draft parts | `supportiq.suggestion.outcomes` | % | — |
| | LLM tokens by direction; LLM cost | `supportiq.llm.tokens`, `supportiq.llm.cost` | {token}, USD | — |
| | Pseudonymization failures; masks applied by type; job lease expirations | `supportiq.pseudonymization.outcomes`, `supportiq.masking.applied`, `supportiq.suggestion_job.lease_expirations` | {message}, {mask}, {job} | — |
| Staff outcomes | Approve, edit, reject, and escalate rates by intent | `supportiq.staff.decisions` | % | — |
| | Staff reason codes by decision | `supportiq.staff.reason_codes` | {reason_code} | — |
| | Handling time p50, assisted against manual | `supportiq.ticket.handling.duration` | s | Assisted 20 % below manual, NFR-11 |
| Ticket trace | Variables `ticket_id` and `trace_id`. A trace search by the span attribute `ticket_id` (LOG-07), the trace of `trace_id`, and its log lines from Loki filtered by `trace_id`, of `backend` and, in phase B, of `ai-service` | Tempo, Loki | — | — |
| Backend | Requests per second, `5xx` share, and p50 and p95 latency, by route; log lines per level; the newest `warning` and `error` lines with their trace IDs | `http.server.request.duration` of `backend`, Loki | req/s, %, s, {line} | 1 % on the `5xx` share, NFR-08 |
| ai-service | The same panels for `ai-service`, plus p50 and p95 per pipeline step | `http.server.request.duration` and `supportiq.pipeline.step.duration` of `ai-service`, Loki | req/s, %, s, ms, {line} | — |

Before phase B, the ai-service dashboard shows only what `backend` measures of it: the step durations of `analysis`, `llm`, and `total`, and the calls that failed. Its other panels name phase B as the reason they are empty.

1. The PromQL names follow the translation of OTLP names that each destination applies, such as dots to underscores and a `_total` suffix for counters. The implementation reads the real names in the local Prometheus before it writes a query, and checks them again in Grafana Cloud.
2. In the local run, `otel-lgtm` loads the files through a Grafana provisioning file, `deploy/observability/provisioning/dashboards.yaml`, mounted read-only with the dashboard folder. The implementation checks the provisioning path of the image `0.41.0` before it writes the mount.
3. In Grafana Cloud, an Editor creates the folder "SupportIQ", imports each file into it in the Grafana interface, and sets System overview as the home dashboard. A dashboard changed in the interface is exported and committed (LOG-26).
4. A check script, `deploy/observability/check_dashboards.py`, uses only the Python standard library and runs as a pre-commit hook on the dashboard files: it fails when a panel has no unit (LOG-28), when the UID is not the fixed one, when the tag `supportiq` or the links bar is missing, or when a panel names a data source other than the variables ([RULE-03](../rules/README.md#enforcement); the [repository checks guide](../guides/repository-checks.md) lists it).

### Thresholds on panels

Alerts are thresholds on panels, and nobody is paged ([LOG-32](../rules/logging-and-observability.md#alerts-and-retention)). A panel turns red when its value over the time range of the dashboard crosses the threshold. A threshold comes from a requirement where one exists; a guardrail counter that should stay at 0 turns red at its first occurrence.

| Panel | Slice | Threshold | Decision it informs | Owner | First action |
|---|---|---|---|---|---|
| End-to-end p95 (System overview) | Suggestions triggered by `ticket_created`, without `cancelled` | > 12 s (NFR-08) | The region and `min_containers` of `ai-service` ([ADR-0018, Validation](../decisions/0018-hosting-of-ai-service-on-modal.md#validation)) | Owner of `ai-service` | Open AI pipeline: compare the step p95 with the cold starts in the trace of a slow suggestion |
| End-to-end p50 (System overview) | The same | > 4 s (NFR-08) | The same | Owner of `ai-service` | The same |
| HTTP `5xx` share (System overview, Backend) | All routes of `backend`, then the route variable | > 1 % (NFR-08) | Whether a release of `backend` is rolled back | Owner of `backend` | Filter the Backend dashboard by route, open the newest `error` line and its trace |
| AI error rate (System overview) | Draft parts `unavailable` or `llm_unavailable` | > 1 % (the error rate of NFR-08) | Whether staff fall back to manual handling too often (NFR-07) | Owner of `ai-service` | Split by reason code on AI pipeline: `ai_service_unavailable` points to Modal, `llm_unavailable` and `budget_exceeded` to the LLM call |
| Pseudonymization failures (AI pipeline) | `outcome=failed` | > 0 | The detectors and the pre-send check ([ADR-0029](../decisions/0029-rule-based-detectors-and-a-pre-send-check.md)) | Security reviewer | Find the `pseudonymization.failed` line and its error type through the trace of the suggestion |
| Masks applied (AI pipeline) | All types | > 0 | Whether pseudonymization missed a value ([SEC-06](../rules/security-and-privacy.md#data-sent-to-llm-providers), NFR-06) | Security reviewer | Find the suggestion through its trace and read its `mask_count_by_type` in the `backend` records, to see which kind of value pseudonymization missed |
| Job lease expirations (AI pipeline) | All jobs | > 0 | The lease and timeout settings of the suggestion job queue ([ADR-0011](../decisions/0011-deployment-and-runtime-topology.md#suggestion-job-queue)) | Owner of `backend` | Open the trace of the expired job and check where its time went |

The owners are roles until the team names a person for each ([Open questions](#open-questions)).

### Grafana links in dev mode

- Local run with `--observability`: `deploy/local/compose.yaml` passes to `frontend`, whose dev server keeps dev mode available ([local run design](local-run.md#ports-and-settings)):
  - `VITE_GRAFANA_TRACE_URL=http://127.0.0.1:<port>/d/supportiq-ticket-trace/ticket-trace?var-trace_id={trace_id}`;
  - `VITE_GRAFANA_SYSTEM_OVERVIEW_URL=http://127.0.0.1:<port>/d/supportiq-system-overview/system-overview`;
  - `VITE_GRAFANA_AI_PIPELINE_URL=http://127.0.0.1:<port>/d/supportiq-ai-pipeline/ai-pipeline`;
  - where `<port>` is `LOCAL_GRAFANA_PORT`. Without `--observability`, the three settings stay unset and no link shows.
- Deployed demo: dev mode is available in the build of Cloudflare Pages, as the project lead stated on 2026-12-02. The [console UI design](console-ui.md#frontend-settings), the [deploy guide](../../deploy/README.md), and `frontend/.env.example` still say that the demo deployment keeps it off, so they change with this design ([Changes to approved documents](#changes-to-approved-documents)). Once the Grafana Cloud stack exists, the project lead sets the three settings in the Pages project with the Grafana URL of the stack in place of `http://127.0.0.1:<port>`, with the same paths, and redeploys `frontend`, because Vite reads `VITE_` settings at build time. A link opens Grafana Cloud, which asks for a sign-in: a named Editor or the shared Viewer ([ADR-0016](../decisions/0016-hosting-on-free-tiers.md#telemetry-on-grafana-cloud), statement 3).

### Phase B: `ai-service`

Phase B starts only when ADR-0039 is Accepted. It follows ADR-0039 statement by statement:

1. The allow-list file becomes `egress-allow-list.v2.json` with two lists, `llm_hosts` and `telemetry_hosts`. `telemetry_hosts` is empty until the Grafana Cloud stack exists.
2. The egress module creates the telemetry client: from `create_egress_client` bound to `telemetry_hosts` for `otlp`, or, for `otlp_local` only, a client that reaches only `otel-lgtm` or a loopback address over plain HTTP without an authorization header. The Modal entry point refuses to start with `otlp_local`.
3. A span exporter, a metric exporter, and a log exporter encode with `encode_spans`, `encode_metrics`, and `encode_logs` of `opentelemetry-exporter-otlp-proto-common` and post with the telemetry client, with `Content-Type: application/x-protobuf` and the export timeout. A failure drops the batch.
4. The settings are the five settings of `backend` above, with the same names and meanings. `OTLP_AUTHORIZATION_HEADER` is a Modal Secret on Modal. Startup stops with `settings.invalid` in the cases of ADR-0039, Destination and egress, statement 5.
5. The spans are the step spans of LOG-20 with the attributes of LOG-21, plus `judge_draft` and `regenerate_draft` for the runtime judge of [ADR-0038](../decisions/0038-ai-service-changes-with-the-fit3-v19-release.md), the stage `llm_judge` of the pipeline trace of the [developer observability design](developer-observability.md). This PR adds both names to LOG-20. The span processor keeps only its allow-list, as in `backend`.
6. `opentelemetry-instrumentation-fastapi` creates the server span of each request, continues a valid `traceparent`, and records `http.server.request.duration` with the stable HTTP conventions, as in `backend`. It replaces the hand-written extraction in `trace_context.py`, which keeps only reading the current trace ID for log lines and Problem Details ([ADR-0039, Instrumentation and dependencies](../decisions/0039-telemetry-export-from-ai-service.md#instrumentation-and-dependencies)).
7. The metrics are `http.server.request.duration` and `supportiq.pipeline.step.duration` with the step names of LOG-20. Token counts and cost stay span attributes on `generate_draft` (LOG-21), never metrics of `ai-service`, because `backend` counts them.
8. The logs follow the rules of [Logs of `backend`](#logs-of-backend), through the logging setup of `ai-service`, which already has the same allow-list and redaction ([ADR-0039, Content](../decisions/0039-telemetry-export-from-ai-service.md#content), statement 4).
9. The local run with `--observability` sets `TELEMETRY_EXPORTER=otlp_local` and `OTLP_ENDPOINT=http://otel-lgtm:4318` for `ai-service` too, as for `backend`. The local destination needs no host on `telemetry_hosts` ([ADR-0039, Destination and egress](../decisions/0039-telemetry-export-from-ai-service.md#destination-and-egress), statement 4), so the local run shows the spans, metrics, and logs of `ai-service` before the Grafana Cloud stack exists.

### Data and contracts

- No contract changes. Every field that `backend` reads already exists in the `ai-service` contract, and `frontend` settings already exist.
- No database schema change: metrics are recorded from values in memory at the moment of the action.
- Settings change in `backend` as listed in [Settings of `backend`](#settings-of-backend); `backend/.env.example`, the local run, and the deploy guide change with them.
- The egress allow-list file of `ai-service` gets a new version in phase B (ADR-0039).

### Errors and guardrails

The product guardrails are not affected: telemetry never decides, sends, or blocks anything, staff still approve every reply, and abstention and manual handling do not change. Every failure below leaves requests and suggestions as they are.

| Failure | Behavior | Test |
|---|---|---|
| The destination is down, refuses, or times out | Each exporter drops its batch after `OTLP_EXPORT_TIMEOUT_MS`; requests answer as without export (LOG-02) | Integration test with exporters that raise and that block: the request answers with the same status, and no exception reaches it |
| `TELEMETRY_EXPORTER` is `otlp` or `otlp_local` without `OTLP_ENDPOINT`; `otlp` with an endpoint that is not `https`; `otlp_local` with a host other than `otel-lgtm` or a loopback address; `OTLP_AUTHORIZATION_HEADER` with any value other than `otlp`; `otlp_local` in the Modal entry point of `ai-service` | `settings.invalid` names the setting, never its value, and the component does not start | Settings unit tests, as for the settings of today, and a test of the Modal entry point |
| A log record holds Confidential text | The exported record has the fields of the stdout line after the allow-list and the redaction | The guardrail test `test_no_confidential_data_in_telemetry.py` covers exported logs and metrics with an in-memory log exporter and metric reader, with its samples of message text, display names, order IDs in URLs, addresses, passwords, and a cookie value (TEST-26) |
| A request path holds an order ID | `http.route` holds the route template; the raw path, the query, and `server.address` are not kept by the View | The same guardrail test reads the attributes of `http.server.request.duration` |
| An attribute outside the table reaches a metric | The View drops it | Unit test of the metrics adapter with an extra attribute |
| A transaction rolls back | No metric is recorded | Unit tests of each call site with a failing commit |
| The process stops with readings, spans, or log records not yet exported | The lifespan flushes the three providers within one deadline of `OTLP_EXPORT_TIMEOUT_MS`, then drops the rest ([Shutdown](#shutdown)) | Integration test: a reading recorded just before shutdown reaches an in-memory exporter; with a blocking exporter, shutdown ends within the deadline |
| An export fails and logs about it | The `opentelemetry` loggers write to stdout only, so the failure is not exported again | Unit test of the log handler with a record of an `opentelemetry` logger |
| Grafana Cloud refuses data over a free-tier limit | Same as a refused export | The series count of the local run is recorded before the first export to Grafana Cloud ([Testing and evaluation](#testing-and-evaluation)) |
| The dashboard provisioning file is wrong in the local run | Grafana starts without the dashboards; telemetry still arrives | `deploy/local/tests/smoke-check.sh` asks Grafana for each of the six UIDs and for the home dashboard with `--observability` |
| Phase B: a telemetry host outside `telemetry_hosts`, or the Gemini host, is called by the telemetry client | Refused before connecting, batch dropped | The guardrail test of SEC-40 in `ai-service` (ADR-0039, Validation) |

## Alternatives considered

- **Readiness of `ai-service` from `supportiq.ai_service.unavailable` over the suggestions.** The design before the revision of 2026-12-03. Replaced, because the counter counts every failed call, and a suggestion whose call was retried counted more than once, so the share fell below the real one.
- **Data source variables without a regex.** The design before the revision of 2026-12-10. Replaced, because a variable chosen only by type picks the first data source of that type by name, and Grafana Cloud adds data sources of the same types as the stack's own.
- **Keep `TRACE_EXPORTER` and add one endpoint setting per signal.** It changes no existing name, but three endpoints for one destination can point at different hosts, which the outbound guardrail test would have to check one by one, and "trace exporter" would also govern metrics and logs. One switch and one base URL follow the OTLP convention of signal paths and stay the same in both components.
- **Derive metrics from the events of the event recorder.** It needs no new port, but events do not carry the token counts, the cost, the step latencies, or the mask counts, and a metric would depend on the attributes of a log event without a type. A typed port is explicit and testable.
- **Count each reason code on the outcome metric, as LOG-24 lists it.** A suggestion with three reason codes would count three times in every sum by status, unlike the report. Two metrics keep both sums right.
- **Let `ai-service` emit the LLM and mask metrics in phase B.** `ai-service` sees them first, but `backend` already receives them in the contract, and two emitters would count every draft twice. `backend` stays the only emitter, and phase A does not wait for ADR-0039.
- **Collect the stdout logs with a collector, such as Grafana Alloy, instead of exporting them from the process.** It avoids the unstable log modules, but it adds a container in the local run and a service on Render, which ADR-0016 excludes, and Render keeps no collector of its own.
- **One dashboard per HTTP route.** Each screen would be small, but dozens of files would repeat the same panels and change together. A `route` variable on the Backend and ai-service dashboards gives the same view per route from one file.
- **Keep the logs of `ai-service` in the Modal logs only.** It was the first draft of ADR-0039. The logs of `ai-service` pass the same redaction as those of `backend`, which this design exports, and `ai-service` receives only pseudonymized text, so the team chose one screen for both ([ADR-0039, Pros and cons](../decisions/0039-telemetry-export-from-ai-service.md#pros-and-cons-of-the-options)).
- **Provision the Grafana Cloud dashboards from the command line or with a script.** It removes the manual import, but it needs an API token with write access to dashboards and code to maintain; Grafana's own import covers six files.

## Testing and evaluation

Required tests ([TEST-01](../rules/testing.md#required-tests-per-change)):

- Unit tests of the metrics adapter with an in-memory metric reader: each method records its metric with its name, unit, type, and attributes; the Views drop other attributes; the buckets of `supportiq.suggestion.duration` include 4 s and 12 s.
- Unit tests of every call site: the job runner (outcomes, reason codes, duration, step durations, tokens, cost, masks, unavailable, lease expirations), pseudonymization (both outcomes), replies and escalations (decisions, staff reason codes, handling time with and without a first view before the reply), each with a rolled-back transaction that records nothing.
- Unit tests of the log handler: the exported record equals the stdout line, its trace context is set, `debug` is not exported, and `opentelemetry` records are not exported.
- Settings tests for the new and renamed settings.
- The guardrail tests: `test_no_confidential_data_in_telemetry.py` and `test_no_confidential_data_in_workflow_telemetry.py` cover exported logs and metrics; `test_outbound_destinations.py` names `otlp_endpoint` instead of `otlp_traces_endpoint`.
- An integration test with failing and blocking exporters (LOG-02), and the shutdown test of [Shutdown](#shutdown).
- The dashboard check script with a valid file and one file per failure it detects.
- `deploy/local/tests/test-local-run.sh` for the new settings and the Grafana links; `smoke-check.sh` for the dashboard UIDs.
- Phase B: the tests that ADR-0039, Validation, lists.

Measured and recorded in the [local run guide](../guides/local-run.md), in a local run with `--observability` after the smoke check:

- the number of active metric series in the local Prometheus, against the 10,000 series of the Grafana Cloud free tier;
- the memory of `backend` with `TELEMETRY_EXPORTER=otlp` and with `none`, with `docker stats`, against the RAM part of NFR-08;
- that every panel of the six dashboards shows data, or names why it cannot yet (for example the latency per step of LOG-20 before phase B).

After the first deploy of phase B with export on, the cold start and the memory in use of the Modal function are measured with `TELEMETRY_EXPORTER=otlp` and with `none`, and recorded in the [deploy guide](../../deploy/README.md) ([ADR-0039, Validation](../decisions/0039-telemetry-export-from-ai-service.md#validation)).

## Observability

- No new event. Export failures are logged by the OpenTelemetry SDK through its own loggers, which the logging setup forwards as `log.forwarded` to stdout only ([Logs of `backend`](#logs-of-backend), statement 4).
- No new span in phase A. Phase B adds the spans of LOG-20 in `ai-service`, with `judge_draft` and `regenerate_draft`.
- The metrics are those of [Metrics](#metrics). The `backend` README lists them next to its events.

## Security and privacy

- Data classes: only Internal data leaves a component in telemetry: IDs, versions, statuses, reason codes, counts, durations, and route templates ([SEC-01](../rules/security-and-privacy.md#data-classification)). Message, draft, reply, and staff note text, names, order IDs, addresses, placeholder values, and secrets never do ([LOG-29](../rules/logging-and-observability.md#privacy-in-telemetry)).
- What leaves `backend`: spans as today, plus metrics and the redacted log records, to the telemetry destination in its settings, which [SEC-40](../rules/security-and-privacy.md#transport-and-runtime) already allows. The outbound guardrail test keeps that destination the only telemetry host.
- What leaves `ai-service`: nothing in phase A; in phase B, its spans, metrics, and redacted log records, as ADR-0039 allows.
- The Grafana Cloud token of `backend` gets the scopes `traces:write`, `metrics:write`, and `logs:write` and no other ([SEC-13](../rules/security-and-privacy.md#secrets)); step 9 of the deploy guide changes from `traces:write` only. The token of `ai-service` is separate (ADR-0039, Secrets).
- The changes to the logging setup and the span, log, and metric redaction are telemetry redaction, so their PRs need two approvals ([SEC-35](../rules/security-and-privacy.md#security-review)).
- Grafana Cloud sign-in stays as ADR-0016 decides: 2 named Editors and 1 shared Viewer.
- Plain HTTP carries telemetry only with `otlp_local`, which only the local run sets; every other export uses TLS ([SEC-28](../rules/security-and-privacy.md#transport-and-runtime)).
- The resource of every signal is built from fixed values, so no environment variable adds an attribute that the allow-lists do not cover.

## Changes to approved documents

Accepted with this design, in the implementation PRs:

| Document | Change |
|---|---|
| [Logging and observability rules](../rules/logging-and-observability.md), LOG-24 | The four changes of [Metrics](#metrics) |
| [Logging and observability rules](../rules/logging-and-observability.md), LOG-20 | `judge_draft` and `regenerate_draft` join the steps of `ai-service`, in the PR of `ai-service` |
| [Backend foundation design](backend-foundation.md), settings table | `trace_exporter` becomes `telemetry_exporter` with `none`, `otlp`, and `otlp_local`, for spans, metrics, and logs |
| [Local run design, Observability profile](local-run.md#observability-profile) | The bullet "Only what exists today is exported" is replaced by this design: `backend` exports all three signals, the dashboards are loaded, and `frontend` gets the Grafana links |
| [Deploy guide](../../deploy/README.md) | Step 9: the token scopes, the renamed settings, and the import of the dashboards. The Pages settings: `VITE_DEV_MODE` as it is set today, and the three Grafana links |
| [Console UI design, Frontend settings](console-ui.md#frontend-settings) | The row `VITE_DEV_MODE`: the demo deployment has dev mode available, as the project lead stated on 2026-12-02 |
| `frontend/.env.example` | The comment of `VITE_DEV_MODE`, which says to keep it off in the demo deployment |
| [`backend` README](../../backend/README.md) | Settings, metrics, Known limits (#2 closes) |
| [Local run guide](../guides/local-run.md) | The dashboards, the links, and the measurements of [Testing and evaluation](#testing-and-evaluation) |
| [Repository checks guide](../guides/repository-checks.md) | The dashboard check |

## Rollout

The goal is one: phases A and B together. Once this design is Approved and ADR-0039 is Accepted, the four streams below start together. If ADR-0039 is still Proposed when this design is approved, S1 to S3 start and S4 waits. The streams own disjoint files. S1 to S3 share one branch, where one session owns every shared file and merges the streams; S4 has a branch of its own.

| Stream | Owns | Depends on |
|---|---|---|
| Main session | `backend/app/platform/settings.py`, `backend/app/platform/adapters/telemetry.py` with the metrics adapter, `backend/app/composition_root/`, `backend/.env.example`, the guardrail tests, `docs/`, `backend/README.md` | This design approved; the metrics adapter starts once S1 has written the port |
| S1: metrics of `backend` | The new metrics port in `backend/app/platform/domain/` with its fake, written first from the table of [Metrics](#metrics); the call sites in `suggestions/`, `pseudonymization/`, and `tickets/`, and their unit tests | Nothing; the port follows the table of [Metrics](#metrics) |
| S2: logs of `backend` | A new log export module in `backend/app/platform/adapters/` and its unit tests; the hook in `logging_setup.py` | The setting names of [Settings of `backend`](#settings-of-backend) |
| S3: dashboards and the local run | `deploy/observability/`, `deploy/local/` with the telemetry settings of both components, `.pre-commit-config.yaml` for the check, `docs/guides/local-run.md`, `deploy/README.md` | The metric and setting names of this design; real data from S1 and S4 to check the queries |
| S4: `ai-service` (phase B) | `ai-service/` only | ADR-0039 Accepted |

1. Streams write and run unit tests only. The heavy checks, the full `backend` tests against PostgreSQL, the `ai-service` tests that load models, and the local run with `--observability`, run one at a time and never in parallel.
2. The work lands in two PRs that each stay reviewable ([WF-11](../rules/workflow.md#pull-requests)): `backend` with `deploy/` (S1 to S3), then `ai-service` (S4). Each branch is committed per stream after review, and each PR needs two approvals (SEC-35).
3. After the merge: the project lead creates the Grafana Cloud stack and the token, sets `TELEMETRY_EXPORTER`, `OTLP_ENDPOINT`, and `OTLP_AUTHORIZATION_HEADER` on Render, creates the folder "SupportIQ", imports the six dashboards, sets System overview as the home dashboard, sets the three Grafana links in the Pages project and redeploys `frontend`, and checks one trace, one log line, one metric, and each link in Grafana Cloud ([deploy guide, First-deploy checklist](../../deploy/README.md#first-deploy-checklist)).
4. On the deployed demo, `ai-service` exports nothing until the telemetry host is added to `telemetry_hosts` by a PR with two approvals, after the stack exists; then `ai-service` is redeployed on Modal. The local run needs no such PR.
5. Rollback: `TELEMETRY_EXPORTER=none` on Render, or on Modal in phase B, stops every export without a code change.

## Open questions

- Who owns each threshold of [Thresholds on panels](#thresholds-on-panels)? The table names roles: the owners of `backend` and `ai-service`, and a security reviewer.
- The OTLP host of the Grafana Cloud stack, known once the stack exists ([ADR-0039, Open questions](../decisions/0039-telemetry-export-from-ai-service.md#open-questions)).
