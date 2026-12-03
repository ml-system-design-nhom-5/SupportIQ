# ADR-0039: Telemetry export from `ai-service`

- **Status:** Accepted
- **Date:** 2026-12-03
- **Deciders:** Project lead and FatPandaC8. A change of the egress allow-list needs two approvals ([SEC-35](../rules/security-and-privacy.md#security-review))
- **Related:** [Requirements](../product/requirements.md) (FR-07, FR-09, NFR-06), [ADR-0007](0007-observability-stack.md), [ADR-0010](0010-pseudonymization-and-egress-control.md#egress-control), [ADR-0016](0016-hosting-on-free-tiers.md#telemetry-on-grafana-cloud), [ADR-0018](0018-hosting-of-ai-service-on-modal.md#egress), [logging and observability rules](../rules/logging-and-observability.md), [security rules](../rules/security-and-privacy.md), [#27](https://github.com/ml-system-design-nhom-5/SupportIQ/issues/27)

## Context

- [ADR-0007](0007-observability-stack.md) sends logs, traces, and metrics of `backend` and `ai-service` over OpenTelemetry Protocol (OTLP) to one Grafana screen. [LOG-01](../rules/logging-and-observability.md#setup) requires both components to export all three signals. [LOG-20](../rules/logging-and-observability.md#traces) lists one span per pipeline step of `ai-service`, and [LOG-21](../rules/logging-and-observability.md#traces) lists the attributes of those spans, token usage and cost included.
- [ADR-0010, Egress control](0010-pseudonymization-and-egress-control.md#egress-control), statement 1: `ai-service` MUST call outside the system only the LLM provider hosts on the egress allow-list. Statement 2: the allow-list is a versioned file that contains only the LLM provider host names, and changing it is a security change with two approvals ([SEC-35](../rules/security-and-privacy.md#security-review), [SEC-40](../rules/security-and-privacy.md#transport-and-runtime)).
- [ADR-0018, Egress](0018-hosting-of-ai-service-on-modal.md#egress): Modal offers no outbound allow-list for a function, so egress is enforced in code. [`egress.py`](../../ai-service/app/platform/adapters/egress.py) holds the only factory of HTTP clients that leave the system, `create_egress_client`. Its clients refuse, before they connect, a request that is not HTTPS on the default port to a host of the packaged file [`egress-allow-list.v1.json`](https://github.com/ml-system-design-nhom-5/SupportIQ/blob/c0359b0dabcd1761f69f635afd806c6ff3b60b55/ai-service/app/platform/adapters/egress-allow-list.v1.json), which holds only `generativelanguage.googleapis.com`. They read no proxy from the environment and follow no redirect. The guardrail test [`test_egress_allow_list.py`](../../ai-service/tests/integration/guardrails/test_egress_allow_list.py) fails when the file holds another host, or when other code of `ai-service` creates an HTTP client, opens a socket, or imports `requests`, `urllib3`, `httpcore`, `aiohttp`, `http.client`, `urllib.request`, or `huggingface_hub`.
- [ADR-0018, Follow-ups](0018-hosting-of-ai-service-on-modal.md#follow-ups): a telemetry export of `ai-service` adds a second host outside the system that receives data from `ai-service`, so a decision that changes statement 1 of ADR-0010 comes first.
- Today `ai-service` uses only the OpenTelemetry API, `opentelemetry-api` 1.45.2, its one OpenTelemetry dependency: [`trace_context.py`](../../ai-service/app/platform/adapters/trace_context.py) continues the trace of a valid `traceparent` by hand, its log lines carry the trace ID, and it writes its logs as JSON lines to stdout, which Modal keeps in the logs of the app. No span leaves the process, and no span exists for the pipeline steps ([`ai-service` README](../../ai-service/README.md), [#27](https://github.com/ml-system-design-nhom-5/SupportIQ/issues/27)). A trace in Grafana therefore ends at the span `call_ai_service` of `backend`.
- [ADR-0038](0038-ai-service-changes-with-the-fit3-v19-release.md) adds the runtime judge: every draft that passes the grounding check is evaluated by a second LLM call and regenerated once on `fail`. The steps of LOG-20 do not name the judge or the regeneration.
- `backend` already exports traces over OTLP/HTTP. Its span processor drops every attribute outside an allow-list, keeps only `exception.type` on exception events, and keeps only the code of a span status ([`telemetry.py`](../../backend/app/platform/adapters/telemetry.py)). Its exporter, `opentelemetry-exporter-otlp-proto-http`, sends with the library `requests` and can load its session from an environment variable. The encoders of `opentelemetry-exporter-otlp-proto-common`, `encode_spans`, `encode_metrics`, and `encode_logs`, build the OTLP protobuf request without opening a connection.
- The logging setup of `ai-service` follows that of `backend`: every record is one JSON line with the fields of LOG-09, only allow-listed attributes survive, every string is redacted for the generic personal-data patterns, and records of libraries become `log.forwarded` events with a redacted message and only the error type of a traceback ([`logging_setup.py`](../../ai-service/app/platform/adapters/logging_setup.py)). Modal already receives these lines as the logs of the app.
- The logs API and SDK of OpenTelemetry Python live in modules whose names start with an underscore (`opentelemetry._logs`, `opentelemetry.sdk._logs`), and so does the log encoder (`opentelemetry.exporter.otlp.proto.common._log_encoder`). In 1.45.2 the SDK states "Since logs are not stable yet this WILL be removed in future releases" on its deprecated names, and the changelog of the project states that stabilizing the log signal "would require making deprecations and breaking changes" ([OpenTelemetry Python changelog](https://github.com/open-telemetry/opentelemetry-python/blob/main/CHANGELOG.md), read on 2026-12-02; the newest release is 1.45.3 of 2026-12-01).
- `ai-service` holds Confidential data in memory: the pseudonymized message, the masked prompt, the draft, and the staff note ([SEC-01](../rules/security-and-privacy.md#data-classification)). [LOG-29](../rules/logging-and-observability.md#privacy-in-telemetry) forbids all of it in telemetry. A span attribute, an exception message, or a log message that carries such text would send it to the telemetry destination.
- [ADR-0016, Telemetry on Grafana Cloud](0016-hosting-on-free-tiers.md#telemetry-on-grafana-cloud): one free Grafana Cloud stack receives the telemetry of the deployed demo over OTLP without a collector, and local runs keep the `otel-lgtm` container of ADR-0007. The stack is not set up yet ([deploy guide, Setup order](../../deploy/README.md#setup-order)), so its OTLP host is not known. The free tier allows 10,000 active metric series ([ADR-0016, Platforms](0016-hosting-on-free-tiers.md#platforms)).
- In the local run, `backend` sends its traces over plain HTTP to `http://otel-lgtm:4318/v1/traces` inside the Compose network ([`compose.yaml`](../../deploy/local/compose.yaml)). [SEC-28](../rules/security-and-privacy.md#transport-and-runtime) requires TLS for every connection outside local development. Outside the Compose network, a resolver can complete a single-label name such as `otel-lgtm` with a DNS search domain, so the name can reach a host that nobody reviewed.
- The OpenTelemetry SDK reads settings from the environment: `Resource.create` merges `OTEL_RESOURCE_ATTRIBUTES` and `OTEL_SERVICE_NAME` into the resource of every span, metric, and log record.
- [SEC-13](../rules/security-and-privacy.md#secrets): each environment and each component has its own keys, with the narrowest scope the provider allows.

## Decision drivers

1. **Safety and privacy:** no Confidential or Secret data leaves `ai-service` in telemetry (LOG-29), and `ai-service` connects only to reviewed hosts, checked in its one egress module (SEC-40).
2. **Traceability:** one trace shows the pipeline steps inside `ai-service` under the trace ID of the ticket's request (FR-07, ADR-0007 driver 1).
3. **Reliability and latency:** a telemetry export never fails or delays a request ([LOG-02](../rules/logging-and-observability.md#setup)), and a wrong destination stops the service at startup instead of failing silently.
4. **Cost and effort:** within the free tier of Grafana Cloud and the Modal credit, without a collector, reusing the redaction of `backend`.

## Considered options

1. Keep `ai-service` without export. `backend` derives the metrics from the fields that `ai-service` already returns, and traces end at `call_ai_service`.
2. Spans and metrics, sent through a client of `create_egress_client` bound to a separate telemetry list of the allow-list file.
3. Spans and metrics with the standard exporter `opentelemetry-exporter-otlp-proto-http`, its endpoint host checked against the allow-list at startup.
4. Spans, metrics, and logs, sent as in option 2.

## Decision

We adopt option 4. The statements below are normative. MUST, MUST NOT, and SHOULD follow [RFC 2119](https://www.rfc-editor.org/rfc/rfc2119).

### Overview

```mermaid
flowchart LR
    subgraph AI["ai-service"]
        STEP["Pipeline steps<br/>(spans and metrics)"] -->|"finished spans,<br/>metric readings"| RED["Redaction:<br/>allow-listed attributes only"]
        RED -->|"redacted batch"| EXP["Exporters:<br/>OTLP encoders, no connection"]
        LOG["Logging setup:<br/>allow-list and redaction"] -->|"redacted log records"| EXP
        EXP -->|"OTLP/HTTP request"| TC["Telemetry client<br/>of the egress module"]
        LLMC["Egress client<br/>bound to the LLM list"]
    end
    TC -->|"HTTPS, telemetry host:<br/>spans, metrics, and logs, Internal data only"| GC["Grafana Cloud stack"]
    TC -->|"otlp_local only (local run), plain HTTP"| LGTM["otel-lgtm container"]
    TC -.->|"any other host, Gemini included:<br/>refused before connecting, batch dropped"| X["Blocked"]
    TC -.->|"timeout or error:<br/>batch dropped, request unaffected"| DROP["Dropped"]
    LLMC -->|"HTTPS: masked prompt"| GEM["Gemini API"]
    LLMC -.->|"telemetry host or any other host:<br/>refused before connecting"| X
    LOG -->|"JSON lines on stdout"| ML["Modal logs,<br/>docker compose logs"]
```

### Signals

1. `ai-service` exports spans, metrics, and logs over OTLP/HTTP with protobuf encoding to one telemetry destination ([LOG-01](../rules/logging-and-observability.md#setup)).
2. Its logs also stay JSON lines on stdout ([LOG-02](../rules/logging-and-observability.md#setup)): on Modal in the logs of the app, in the local run in `docker compose logs`.
3. The setting `TELEMETRY_EXPORTER` takes `none` (the default: nothing leaves the process), `otlp` (export to an HTTPS endpoint whose host is on the telemetry list), or `otlp_local` (export over plain HTTP to the local Grafana stack, statement 4 of Destination and egress). `backend` uses the same setting with the same values.
4. Only the telemetry setup module imports the log modules of OpenTelemetry Python, and their versions stay pinned. An upgrade of OpenTelemetry Python is a PR of its own.

### Instrumentation and dependencies

1. `ai-service` adds `opentelemetry-sdk`, `opentelemetry-exporter-otlp-proto-common`, and `opentelemetry-instrumentation-fastapi` with the packages it requires, at the versions that `backend` pins (1.45.x and 0.66b2), justified where they are configured ([WF-27](../rules/workflow.md#dependencies)).
2. The FastAPI instrumentation creates the server span of each request and continues a valid `traceparent` ([LOG-05](../rules/logging-and-observability.md#correlation)). It replaces the hand-written extraction in `trace_context.py`, which keeps only reading the current trace ID for log lines and Problem Details, so a `traceparent` is parsed in one place. As in `backend`, the telemetry setup module opts in to the stable HTTP conventions, so the request metric is `http.server.request.duration`.
3. The resource is built from fixed values: `service.name` is `ai-service`, plus the service version. The SDK reads no `OTEL_*` variable from the environment, neither `OTEL_RESOURCE_ATTRIBUTES` and `OTEL_SERVICE_NAME` nor an exporter setting.

### Destination and egress

1. The egress allow-list file gets a second list, of telemetry hosts, beside the list of LLM provider hosts, in a new version of the file. The LLM client is bound to the LLM list only, and the telemetry client to the telemetry list only, so neither client can reach a host of the other list.
2. The telemetry list holds at most one host: the OTLP host of the Grafana Cloud stack of [ADR-0016](0016-hosting-on-free-tiers.md#telemetry-on-grafana-cloud). It is added by a PR with two approvals once the stack exists ([SEC-35](../rules/security-and-privacy.md#security-review)). Until then the list is empty, and the deployed `ai-service` exports nothing.
3. The exporter MUST send only with a client that the egress module creates, and no other module creates one. For the telemetry list, that client comes from `create_egress_client`: HTTPS on the default port, no proxy from the environment, no redirect. For the local destination of statement 4, the egress module creates a client that reaches only that destination, also without a proxy from the environment or a redirect. The exporters serialize with the encoders of `opentelemetry-exporter-otlp-proto-common`, which open no connection. No exporter library that opens its own connection is used, and the guardrail test keeps forbidding the connecting libraries it lists today.
4. Plain HTTP is allowed only with `TELEMETRY_EXPORTER=otlp_local`, only to the host `otel-lgtm` or a loopback address, and never together with an authorization header. Only the local run sets `otlp_local`: its `compose.yaml` and its native way. The Modal entry point refuses to start with `otlp_local`, so the deployed `ai-service` sends telemetry only over HTTPS to the telemetry list ([SEC-28](../rules/security-and-privacy.md#transport-and-runtime)). The local traffic stays on the machine ([ADR-0007](0007-observability-stack.md), decision driver 5), so it is not a call outside the system in the sense of ADR-0010, Egress control, statement 1.
5. At startup, `ai-service` stops with `settings.invalid` when `TELEMETRY_EXPORTER` is `otlp` and the endpoint is not HTTPS or its host is not on the telemetry list; when it is `otlp_local` and the endpoint is not plain HTTP to `otel-lgtm` or a loopback address; or when an authorization header is set with any value of `TELEMETRY_EXPORTER` other than `otlp`. The event names the setting, never its value.

### Content

1. Span names are the fixed names of [LOG-20](../rules/logging-and-observability.md#traces), plus `judge_draft` and `regenerate_draft` for the runtime judge of [ADR-0038](0038-ai-service-changes-with-the-fit3-v19-release.md), the stage `llm_judge` of the pipeline trace. The implementation PR of `ai-service` adds these two names to LOG-20.
2. Before a finished span reaches the exporter, a span processor in the one telemetry setup module ([LOG-03](../rules/logging-and-observability.md#setup)) keeps only the attributes on its allow-list ([LOG-10](../rules/logging-and-observability.md#log-record-schema)): the release ID and asset versions, counts, outcome statuses, reason codes, token counts, and cost in micro-USD ([LOG-21](../rules/logging-and-observability.md#traces)), plus a fixed list of attributes of the HTTP server instrumentation. Exception events keep only `exception.type`, and a span status keeps only its code, never its description, as in `backend`.
3. `ai-service` emits only the metrics of its own requests and steps: `http.server.request.duration` and `supportiq.pipeline.step.duration`. Their attributes take values only from fixed sets: HTTP methods, route templates, status codes, and step names ([LOG-25](../rules/logging-and-observability.md#metrics)). No identifier and no text is a metric attribute. Token counts, cost, and masks are counted by `backend` only, so nothing is counted twice.
4. An exported log record holds exactly the fields of its stdout line, after the same allow-list and redaction, with `trace_id` and `span_id` as its trace context. No path exports a record that stdout would not show. Records at `info` and above are exported, and records of the loggers under `opentelemetry` are written to stdout only, so an export failure is never exported again.
5. A guardrail test sends Confidential samples through spans, metrics, and logs: message text, prompt text, draft text, a placeholder and the value behind it, a library log message that quotes text, and an exception whose message holds text. It asserts that none of them reaches the encoded payload ([LOG-30](../rules/logging-and-observability.md#privacy-in-telemetry), [TEST-26](../rules/testing.md#guardrail-tests)).

### Reliability

1. Spans, metrics, and logs are exported in the background, by a batch span processor, a periodic metric reader, and a batch log record processor. A request never waits for an export.
2. A failed, refused, or slow export drops its batch within the export timeout, a setting, and never fails a request ([LOG-02](../rules/logging-and-observability.md#setup)). A dropped batch is not retried.

### Secrets

1. The authorization header for Grafana Cloud is a secret setting, kept in a Modal Secret of the `ai-service` app ([ADR-0018, Secrets](0018-hosting-of-ai-service-on-modal.md#secrets)).
2. Its token is a Grafana Cloud access policy token of `ai-service` only, with the scopes `traces:write`, `metrics:write`, and `logs:write` and no other, separate from the token of `backend`, so each can be revoked alone ([SEC-13](../rules/security-and-privacy.md#secrets)).

### Passages of other ADRs that this ADR replaces

| ADR | Passage | Becomes |
|---|---|---|
| [ADR-0010, Egress control](0010-pseudonymization-and-egress-control.md#egress-control), statement 1 | "`ai-service` MUST call outside the system only the LLM provider hosts on the egress allow-list" | `ai-service` MUST call outside the system only the LLM provider hosts and the telemetry host on the egress allow-list, each through the client bound to its list |
| [ADR-0010, Egress control](0010-pseudonymization-and-egress-control.md#egress-control), statement 2 | "It contains only the LLM provider host names" | It contains the LLM provider host names and, in a separate list, at most one telemetry host |
| [ADR-0018, Egress](0018-hosting-of-ai-service-on-modal.md#egress), statement 1 | "a versioned allow-list file that holds only the Gemini host" | a versioned allow-list file that holds the Gemini host and, in a separate list, the telemetry host |
| [ADR-0016, Telemetry on Grafana Cloud](0016-hosting-on-free-tiers.md#telemetry-on-grafana-cloud), statement 1 | "`backend` sends OTLP straight to the OTLP endpoint of the stack" | `backend` and `ai-service` send OTLP straight to the OTLP endpoint of the stack |
| [ADR-0016, Telemetry on Grafana Cloud](0016-hosting-on-free-tiers.md#telemetry-on-grafana-cloud), statement 4 | "The OTLP endpoint is a setting of `backend`" | The OTLP endpoint is a setting of `backend` and of `ai-service`; for `ai-service`, its host must also be on the telemetry list |

[ADR-0018, Egress](0018-hosting-of-ai-service-on-modal.md#egress), statement 3, still holds: no host outside the system other than the Gemini host receives text from `ai-service`, because telemetry holds no text. The rest of ADR-0010, ADR-0016, and ADR-0018 still holds.

## Consequences

### Positive

- One trace shows the steps inside `ai-service`, so the spans of LOG-20 to LOG-22 can be built ([#27](https://github.com/ml-system-design-nhom-5/SupportIQ/issues/27)).
- The latency per step, the token counts, and the cost are measured where they happen, at the granularity of LOG-20.
- Every outbound connection of `ai-service` still passes the one egress module and its guardrail test.
- Separate lists keep a prompt from reaching the telemetry host and telemetry from reaching the LLM provider.
- The Ticket trace dashboard ([LOG-27](../rules/logging-and-observability.md#dashboards)) shows the log lines of both components next to their spans, so a developer reads one screen instead of the Modal logs.

### Negative

- A second host outside the system receives data from `ai-service`. Only Internal data may go there, and that depends on the attribute allow-lists, the redaction, and their tests: one wrong entry could export text. Log messages are where text most often leaks; the redaction of stdout already applies to them, and Modal already receives the same lines.
- `ai-service` keeps its own sending code around the OTLP encoders instead of the standard exporter, and it drops a batch on any error instead of retrying with backoff, so a short outage of the destination loses telemetry.
- The log export depends on modules of OpenTelemetry Python that are not declared stable. An upgrade may need code changes, and pyright may need inline suppressions for the imports ([RULE-04](../rules/README.md#suppressions)).
- `ai-service` gets three new direct dependencies, `opentelemetry-sdk`, `opentelemetry-exporter-otlp-proto-common`, and `opentelemetry-instrumentation-fastapi`, and the packages that the instrumentation requires, justified where they are configured ([WF-27](../rules/workflow.md#dependencies)). Their memory and cold-start cost on Modal are not measured yet ([Validation](#validation)).
- The metric series of `ai-service` count against the 10,000 series of the free tier, and its logs against the 50 GB of logs per month.
- The local exception rests on one setting value. Its guards are the settings check at startup and the refusal of `otlp_local` in the Modal entry point; a deployment that bypassed that entry point would also bypass the refusal.

### Follow-ups

- The [telemetry export and dashboards design](../design/telemetry-export-and-dashboards.md) decides the settings, the attribute allow-list, which component emits each metric of [LOG-24](../rules/logging-and-observability.md#metrics) without counting anything twice, and the dashboards.
- The PR that accepts this ADR updates SEC-08 and SEC-40 ([RULE-06](../rules/README.md#changing-a-rule)), the term Egress allow-list in the [glossary](../glossary.md), and the index notes in [decisions/README.md](README.md). The [`ai-service` README](../../ai-service/README.md) and the [deploy guide](../../deploy/README.md) (the Modal Secret, the token scopes, and step 9 of Setup order) describe the running system, so they change in the implementation PR of `ai-service`.
- The telemetry host is added to the allow-list after the Grafana Cloud stack exists, with two approvals.

## Pros and cons of the options

### Keep `ai-service` without export

- Good, because no new host receives data from `ai-service`, and nothing changes in the egress module or its test.
- Good, because `backend` can still build the metrics of LOG-24 from `llm_usage`, `step_latencies`, and `mask_count_by_type`, which the `ai-service` contract already returns.
- Bad, because a trace ends at `call_ai_service`, the step latencies stay at the three totals that the contract returns, and LOG-01 and LOG-20 to LOG-22 stay unmet for `ai-service`.

### Spans and metrics through the egress client

- Good, because every connection still passes the one egress module, a separate list keeps prompts and telemetry apart, and no log message reaches a second host.
- Bad, because of the sending code to maintain, the dropped batches, and the missing log lines in Grafana: developers search the Modal logs or `docker compose logs` by trace ID, and LOG-01 stays unmet for the logs of `ai-service`.

### Spans and metrics with the standard exporter

- Good, because the standard exporter brings retries with backoff and needs no sending code.
- Bad, because it connects with `requests` outside `create_egress_client`: the guardrail test needs an exception for it, the environment can change its session and endpoint, and a host check at startup does not cover a connection opened later.

### Spans, metrics, and logs

- Good, because it meets LOG-01 in full, the Ticket trace dashboard shows the log lines of `ai-service`, and every connection still passes the one egress module.
- Good, because the logs carry no more risk than those of `backend`, which this design also exports: `ai-service` receives only pseudonymized text, its logs already pass the same allow-list and redaction, and Modal already receives them.
- Bad, because log messages and their attributes are the place where text most often leaks, so a mistake in the redaction would send Confidential text to a second host outside the system.
- Bad, because the log export depends on modules of OpenTelemetry Python that are not declared stable.

## Validation

- The guardrail test of SEC-40 fails when the LLM list holds a host other than the Gemini host, when the telemetry list holds more than one host, when either client reaches a host of the other list or any other host without refusing before it connects, or when code opens a connection outside the egress module.
- The guardrail test of Content, statement 5, finds none of the Confidential samples in the encoded payload of spans, metrics, or logs.
- With a destination that refuses, times out, or is not on the list, requests succeed and the export drops its batch.
- Settings tests: `otlp` with a plain HTTP endpoint or a host outside the telemetry list, `otlp_local` with a host other than `otel-lgtm` or a loopback address, and an authorization header with `otlp_local` each stop startup; the Modal entry point refuses `otlp_local`; no `OTEL_*` variable in the environment changes the resource or the destination.
- After the first deploy with export on, the cold start and the memory in use of the Modal function are measured with `TELEMETRY_EXPORTER=otlp` and with `none`, and recorded in `deploy/README.md`, as [ADR-0018, Validation](0018-hosting-of-ai-service-on-modal.md#validation) did for the function itself.
- In the local run with the observability profile, and later on Grafana Cloud, one trace shows the spans of `backend` and the step spans of `ai-service` under one trace ID, with the log lines of both, and the metrics of `ai-service` are visible.
- Revisit when a Confidential value is found in telemetry (export is turned off first), when Modal offers an outbound allow-list for functions, when OpenTelemetry Python declares its logs stable, or when the free tier limits are reached.

## Open questions

- The OTLP host of the Grafana Cloud stack is known only once the stack exists. Whether the free tier offers the Singapore region at sign-up is not stated by Grafana ([ADR-0016, Platforms](0016-hosting-on-free-tiers.md#platforms)).
