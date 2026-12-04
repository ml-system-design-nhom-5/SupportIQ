# System architecture and design

> **Status:** Draft · **Owner:** team · **Last reviewed:** 2026-12-03

This document explains how SupportIQ is built today: its components, how they run and talk to each other, and the design decisions that shape them, each with its reason and its cost. It is for new members, reviewers, and the course report. Every point is a short summary that links to its source, an ADR, a design, or a rule, and the source wins when they differ ([documentation handbook](../README.md#single-source-of-truth)). How the pipeline inside `ai-service` runs, step by step and thread by thread, is in the [runtime architecture overview](overview.md).

## Architecture in one paragraph

SupportIQ is three components, `frontend`, `backend`, and `ai-service`, that talk only through two versioned HTTP contracts ([ADR-0001](../decisions/0001-system-architecture.md)). `backend` owns every piece of data and every decision that the system enforces, and it is the only path that can send a reply, always after a staff action. `ai-service` keeps no per-ticket state: it classifies the intent, retrieves KB document versions, recommends a route, drafts with citations, and has each draft checked by rules and by an LLM judge, on pseudonymized text only. `ml/` and `eval/` build and check the versioned assets that `ai-service` loads, and are never on the serving path ([ARCH-08](../rules/architecture.md#component-boundaries)). Every failure of the AI path ends in manual handling, never in an unsupported answer.

## Quality priorities that drive the design

The requirements rank quality attributes in this order: correctness and safety, then traceability and human control, then reliability and latency, then cost ([requirements, 5](../product/requirements.md#5-quality-requirements)). When two designs conflict, the higher attribute wins. The table shows which design tactics serve each attribute.

| Quality attribute | Requirement | Main tactics |
|---|---|---|
| Safety and human control | FR-04, FR-06, NFR-05 | One send path in `backend` behind a staff action ([ARCH-05](../rules/architecture.md#component-boundaries)); `ai-service` recommends, `backend` enforces, staff decide ([ARCH-06](../rules/architecture.md#component-boundaries)); the authority rule ([contracts v1 design](../design/contracts-v1.md#authority-rule-fr-06)) |
| Correctness and grounding | FR-02, FR-03, FR-05, NFR-03, NFR-04 | Validity filtering at `as_of`, citations to KB document versions and order fields, a rule-based grounding check, a runtime LLM judge that fails closed, and abstention with reason codes ([ADR-0005](../decisions/0005-intent-independent-retrieval.md), [ADR-0014](../decisions/0014-citations-to-order-context.md), [runtime LLM judge design](../design/runtime-llm-evaluator.md)) |
| Privacy | FR-09, NFR-06 | Pseudonymization in `backend` that fails closed, a second masking layer in `ai-service`, and an egress allow-list enforced in code ([ADR-0010](../decisions/0010-pseudonymization-and-egress-control.md), [ADR-0029](../decisions/0029-rule-based-detectors-and-a-pre-send-check.md)) |
| Traceability | FR-07, NFR-09 | Suggestion records with the `release_id` and every asset version ([ARCH-39](../rules/architecture.md#versioned-assets)), an insert-only audit log, a stored pipeline trace and judge evaluation per draft, and one trace ID across components ([ADR-0007](../decisions/0007-observability-stack.md), [ADR-0039](../decisions/0039-telemetry-export-from-ai-service.md)) |
| Reliability | NFR-07 | Timeouts on every call, a suggestion job queue with leases in PostgreSQL, and manual handling on any AI failure ([ADR-0011](../decisions/0011-deployment-and-runtime-topology.md#suggestion-job-queue)) |
| Latency | NFR-08 | Analysis and draft requested in parallel, one LLM budget of at most 10 s for the writer, the judge, and a regeneration, and progress pushed to the console ([ADR-0022](../decisions/0022-server-sent-events-for-suggestion-progress.md)) |
| Cost | Constraints | Free hosting plans and no extra infrastructure such as a cache, a message broker, or a telemetry collector ([ADR-0016](../decisions/0016-hosting-on-free-tiers.md), [ADR-0011](../decisions/0011-deployment-and-runtime-topology.md#caching-and-updates)) |

## System context

Four roles use the system through one web app ([ADR-0012](../decisions/0012-roles-v1.md)). The only external services on the serving path are the hosting platforms and the LLM provider.

```mermaid
flowchart LR
    CUS(["customer"]) -->|"asks about an order in /shop"| SYS["SupportIQ"]
    STF(["staff and manager"]) -->|"review suggestions, send replies in /console"| SYS
    ADM(["admin"]) -->|"manage internal accounts in /admin"| SYS
    SYS -->|"reply, only after a staff action"| CUS
    SYS -->|"masked prompt, allow-listed host only"| LLM["LLM provider: Gemini API"]
    SYS -.->|"redacted spans, metrics, logs"| OBS["Grafana Cloud (setup pending)"]
    REL["GitHub Releases"] -->|"release archive, checksums checked at deploy"| SYS
```

## Components

Each component has its own README, settings, Dockerfile, tests, and lockfile ([ARCH-10](../rules/architecture.md#component-boundaries)). The full responsibility table is in [ADR-0001, Responsibilities](../decisions/0001-system-architecture.md#responsibilities).

```mermaid
flowchart LR
    subgraph FE["frontend: TypeScript, React"]
        SHOP["/shop"]
        CON["/console"]
        ADMIN["/admin"]
        FN["Pages Function: ingress"]
    end
    subgraph BE["backend: Python, FastAPI"]
        API["HTTP API v1"]
        WRK["suggestion job workers"]
        PSE["pseudonymization"]
    end
    subgraph AI["ai-service: Python, FastAPI"]
        PIPE["intent, retrieval, routing,<br/>drafting, judge"]
        EGR["egress module"]
    end
    FE -->|"backend.openapi.yaml, session cookie"| API
    API -->|"SQL"| DB[("PostgreSQL: tickets, suggestions,<br/>jobs, sessions, pseudonym maps, audit log")]
    WRK -->|"claim job, store results"| DB
    WRK -->|"raw message"| PSE
    PSE -->|"pseudonymized text"| WRK
    WRK -->|"ai-service.openapi.yaml, service token"| PIPE
    PIPE -.->|"timeout, 5xx, invalid response:<br/>part unavailable, manual handling"| WRK
    PIPE -->|"loads at startup"| ART[("release manifest: model, KB,<br/>mapping, index, prompts, routing")]
    PIPE -->|"LLM and telemetry calls"| EGR
```

| Component | Main modules | Owns | Never does |
|---|---|---|---|
| [`frontend`](../../frontend/README.md) | `features/shop`, `features/console`, `features/admin`, `features/session`, and the Pages Function in `functions/` | Screens only; it shows the actions that `backend` allows | Business logic, AI logic, or permission checks |
| [`backend`](../../backend/README.md) | `accounts`, `tickets`, `suggestions`, `pseudonymization`, `commerce`, `audit`, `reports`, `idempotency` | Tickets, suggestions and jobs, staff decisions, replies, simulated commerce data, pseudonym maps, the audit log | Classify intents, choose documents, or write drafts |
| [`ai-service`](../../ai-service/README.md) | `intent`, `retrieval`, `suggestions` (routing, grounding, the pipeline), `drafting` (writer and judge), `release`, `platform` (egress, telemetry) | No per-ticket state; it serves one release manifest at a time ([ARCH-09](../rules/architecture.md#component-boundaries)) | Send anything to a customer, perform a transaction, or read `backend` data |
| [`contracts/`](../../contracts/README.md) | `backend.openapi.yaml`, `ai-service.openapi.yaml`, examples, mocks | The only shared code: each component generates its models from it ([ARCH-01](../rules/architecture.md#component-boundaries)) | — |
| [`ml/`](../../ml/README.md) and [`eval/`](../../eval/README.md) | Run records, the release command, the offline evaluation gate, benchmarks | Versioned assets and their evidence | Serve requests ([ARCH-08](../rules/architecture.md#component-boundaries)) |

The technology of each component is fixed in [ADR-0003](../decisions/0003-tech-stack.md).

## Inside a component: hexagonal architecture

`backend` and `ai-service` both use a hexagonal architecture, also called ports and adapters ([architecture rules, Layers](../rules/architecture.md#layers)). The business rules sit in the center and know nothing about FastAPI, PostgreSQL, Gemini, or PyTorch. Everything that talks to the outside world plugs in at the edge.

### Why hexagonal

The choice follows from the decision drivers of [ADR-0001](../decisions/0001-system-architecture.md) and the principles of the [architecture rules](../rules/architecture.md#principles-for-long-term-extensibility): "stable core, replaceable edges".

| Need of the project | How the hexagon answers it |
|---|---|
| Safety rules must be provable (FR-04, FR-05, FR-06) | Routing, abstention, escalation, the authority rule, and the grounding check are pure domain code, tested with fakes, without a network, a database, or an API key ([ARCH-12, ARCH-13](../rules/architecture.md#layers)) |
| Providers were not chosen at the start | [ADR-0003](../decisions/0003-tech-stack.md) deferred the LLM provider, the embedding model, the vector store, and the artifact storage "behind adapters", so each could be chosen later from measurements |
| The AI part changes often | A new model, a new retrieval method, or a judge arrives as a new adapter or a new port, not as edits across the pipeline ([ARCH-29](../rules/architecture.md#ports-and-adapters)) |
| Four people work in parallel | Each feature has a public API and fixed boundaries, checked by tools in CI, so work streams do not collide |
| The offline evaluation gate must test the served code | The gate builds the same pipeline with other adapters, instead of a copy of the pipeline |

### The layers

```mermaid
flowchart TB
    subgraph EDGE_IN["Driving side: who calls the component"]
        IF["Interface: HTTP handlers, CLI"]
    end
    subgraph CORE["Core: no framework, no SDK"]
        APP["Application: use cases,<br/>transaction boundaries"]
        DOM["Domain: entities, rules,<br/>port interfaces"]
    end
    subgraph EDGE_OUT["Driven side: what the component calls"]
        ADP["Adapters: PostgreSQL, Gemini, DistilBERT,<br/>BGE encoder, index, ai-service client"]
    end
    IF -->|"calls one use case"| APP
    APP -->|"uses rules and ports"| DOM
    ADP -->|"implements a port"| DOM
    ROOT["Composition root"] -->|"creates adapters,<br/>wires them in at startup"| ADP
    ROOT -->|"wires"| APP
    ROOT -->|"wires"| IF
```

- **Domain:** entities, value objects, business rules, and the ports, which are Python `Protocol` classes named for what the domain needs, never for a technology ([ARCH-25](../rules/architecture.md#ports-and-adapters)).
- **Application:** use cases that orchestrate the domain through ports.
- **Interface:** thin HTTP handlers that parse a request, call exactly one use case, and map the result to the contract ([ARCH-14](../rules/architecture.md#layers)). Contract models never enter the domain ([ARCH-15](../rules/architecture.md#layers)).
- **Adapters:** implement the ports and translate third-party errors into domain errors ([ARCH-28](../rules/architecture.md#ports-and-adapters)).
- **Composition root:** the only place that creates adapters, in `app/composition_root/` of each service ([ARCH-21](../rules/architecture.md#composition-root-and-dependency-injection)). Dependencies are passed through constructors; there are no global singletons ([ARCH-22](../rules/architecture.md#composition-root-and-dependency-injection)).

Code is organized by feature first, then by layer inside each feature ([ARCH-16](../rules/architecture.md#feature-modules)), for example `ai-service/app/intent/domain/` and `ai-service/app/intent/adapters/`.

### Ports and their adapters in the code

| Component | Port (domain) | Adapter today | What it lets us change |
|---|---|---|---|
| `ai-service` | `IntentClassifier` | `DistilBertClassifier` in [`intent/adapters/distilbert_model.py`](../../ai-service/app/intent/adapters/distilbert_model.py) | The intent model, and Window Voting, without touching routing |
| `ai-service` | `DocumentSearch` | `SemanticRetriever` with the BGE encoder and `InMemoryIndex`, in [`retrieval/adapters/`](../../ai-service/app/retrieval/adapters/semantic_retriever.py) | The embedding model or the vector store |
| `ai-service` | `DraftWriter` | `BudgetedDraftWriter` over `GeminiClient`, in [`drafting/adapters/`](../../ai-service/app/drafting/adapters/budgeted_draft_client.py) | The LLM provider |
| `ai-service` | `DraftJudge` | `GeminiJudgeClient` in [`drafting/adapters/gemini_judge.py`](../../ai-service/app/drafting/adapters/gemini_judge.py) | The judge model |
| `ai-service` | `ReleaseSource`, `KbDocumentSource` | Files of the release folder | Where the release assets come from |
| `backend` | `AiService` | `HttpAiService`, the client of the `ai-service` contract, [`suggestions/adapters/ai_service_client.py`](../../backend/app/suggestions/adapters/ai_service_client.py) | Where `ai-service` runs; a fake in tests |
| `backend` | `CommerceGateway` | `PostgresCommerceGateway` over the simulated commerce data, [`commerce/adapters/commerce_gateway.py`](../../backend/app/commerce/adapters/commerce_gateway.py) | A real order system later, without changing the ticket workflow ([ADR-0001](../decisions/0001-system-architecture.md#data-ownership)) |
| `backend` | `Detector`, `PseudonymMapStore` | The named-entity detector and the PostgreSQL map store, in [`pseudonymization/adapters/`](../../backend/app/pseudonymization/adapters/named_entity_detector.py) | Detectors of personal data ([ADR-0029](../decisions/0029-rule-based-detectors-and-a-pre-send-check.md)) |
| `backend` | `SuggestionJobStore`, `SuggestionQueue` | The PostgreSQL job table | The queue technology ([ADR-0011](../decisions/0011-deployment-and-runtime-topology.md#suggestion-job-queue)) |
| both | `Clock`, `IdGenerator`, `EventRecorder`, `StepTracer` | System clock, logging, and OpenTelemetry | Time and telemetry in tests ([ARCH-31](../rules/architecture.md#state-time-and-side-effects)) |

Every port has an in-memory fake next to the tests of its feature, such as [`ai-service/tests/unit/suggestions/judge_fakes.py`](../../ai-service/tests/unit/suggestions/judge_fakes.py) and [`backend/tests/unit/suggestions/fakes.py`](../../backend/tests/unit/suggestions/fakes.py) ([ARCH-27](../rules/architecture.md#ports-and-adapters)). This is why no unit test needs an API key or a model download ([ai-service README, Tests](../../ai-service/README.md#tests)).

### How the boundaries are enforced

Rules on paper drift, so CI checks them:

- **import-linter** in [`backend/pyproject.toml`](../../backend/pyproject.toml) and [`ai-service/pyproject.toml`](../../ai-service/pyproject.toml) fails the build when domain or application code imports a framework, a driver, or an SDK, when they import an adapter or interface code, when an adapter imports a contract model or the settings, or when a feature reaches another feature outside its public API (ARCH-11, ARCH-17, ARCH-18). Run it with `uv run lint-imports`.
- **dependency-cruiser** in [`frontend/.dependency-cruiser.cjs`](../../frontend/.dependency-cruiser.cjs) applies the same idea to `frontend`: features expose a public API, only the API layer of a feature reaches the generated client, the model layer is pure, and the Pages Function imports nothing.

### What the hexagon made possible in this project

- **Window Voting changed only an adapter and a pure function.** It lives in `DistilBertClassifier` and in the domain module `window_voting.py`. The `IntentClassifier` port still returns one distribution, so the pipeline, routing, and the gate saw no new step ([Window Voting design](../design/window-voting.md#design)).
- **The runtime judge was added as a new port**, `DraftJudge`, with a Gemini adapter and a fake. The decision logic, critical gates and verdict mapping, is domain code tested without Gemini.
- **The offline evaluation gate runs the served pipeline.** The composition root offers `CandidatePorts`, which wire the intent model and the search of a candidate release, with an LLM step that never calls a provider, so the gate tests the same code that serves requests ([composition root](../../ai-service/app/composition_root/__init__.py)).
- **The same `ai-service` runs in CI, locally, and on Modal.** Only the composition root and the settings differ ([ADR-0030](../decisions/0030-release-archives-and-the-modal-function-of-ai-service.md)).

The cost: more files and indirection than calling the SDK directly, one fake to maintain for each port, and new code must pass the import checks before it can merge.

## Main flow: from a ticket to a reply

A suggestion runs as a job in PostgreSQL, not inside the HTTP request that creates the ticket. `backend` calls the two `ai-service` operations in parallel: the analysis is fast and has no LLM call, and the draft arrives later ([ADR-0005, Endpoints](../decisions/0005-intent-independent-retrieval.md#endpoints)).

```mermaid
sequenceDiagram
    actor C as customer
    actor S as staff
    participant FE as frontend
    participant BE as backend
    participant DB as PostgreSQL
    participant AI as ai-service
    participant LLM as Gemini API

    C->>FE: Submit a request about an order
    FE->>BE: POST ticket
    BE->>DB: Store the ticket, the suggestion, and its job (one transaction)
    BE-->>FE: 201, ticket open
    BE->>DB: A worker claims the job under a lease
    BE->>BE: Pseudonymize the message and run the pre-send check
    alt Pseudonymization fails
        BE->>DB: Both parts unavailable (pseudonymization_failed), nothing sent
    else Text ready
        par Analysis
            BE->>AI: POST /v1/analyses
            AI-->>BE: Intent distribution, documents, routing recommendation
        and Draft
            BE->>AI: POST /v1/drafts
            AI->>AI: Classify, retrieve, filter at as_of, rerank, route
            alt Route is draft
                AI->>LLM: Writer: masked prompt with KB passages and order facts
                LLM-->>AI: Draft text
                AI->>AI: Placeholder and grounding checks
                AI->>LLM: Judge: evaluate the draft
                LLM-->>AI: Verdict
                AI-->>BE: Draft with citations, or llm_unavailable with a reason code
            else Route is abstain or escalate
                AI-->>BE: No draft, status and reason codes
            end
        end
        BE->>DB: Store each part if the attempt and the suggestion are still current
    end
    BE-->>FE: Progress events while a part is pending (server-sent events)
    S->>FE: Approve, edit, reject, or escalate
    FE->>BE: Staff decision, with Idempotency-Key
    BE->>DB: Record the decision and the audit log entry
    BE-->>C: Reply visible in /shop only after staff send it
```

The states of a ticket and of each suggestion part are defined in the [contracts v1 design, Ticket lifecycle](../design/contracts-v1.md#ticket-lifecycle) and [Suggestion lifecycle](../design/contracts-v1.md#suggestion-lifecycle). An AI failure never changes the ticket state: the ticket stays `open` and staff handle it manually.

## The AI pipeline

`ai-service` runs one pipeline for both operations, and only a draft may call the LLM ([ai-service README, Routing](../../ai-service/README.md#routing)). The release in use is named by the [pinned file](../../eval/releases/pinned-release.txt) and serves the DistilBERT intent model `fit3-v19` ([ADR-0036](../decisions/0036-intent-model-fit3-v19-release.md), [ADR-0038](../decisions/0038-ai-service-changes-with-the-fit3-v19-release.md)).

```mermaid
flowchart LR
    MSG["pseudonymized message"] -->|"windows of the text"| CLS["intent model:<br/>Window Voting"]
    MSG -->|"text"| RET["retrieval: BGE encoder and index"]
    RET -->|"candidates"| VAL["validity at as_of:<br/>in effect, expired, conflicting"]
    CLS -->|"pooled intent distribution"| RR["rerank: score + λ × P(document intent)"]
    VAL -->|"valid candidates"| RR
    RR -->|"top-k document versions"| ROUTE{"routing configuration:<br/>τ, δ, sensitive intents and terms"}
    CLS -->|"pooled distribution,<br/>highest sensitive window"| ROUTE
    ROUTE -->|"low confidence, out of scope,<br/>missing or conflicting evidence"| ABS["abstained, with reason code"]
    ROUTE -->|"human_agent"| ESC["escalation_recommended"]
    ROUTE -->|"draft"| WR["LLM writer: draft with citations"]
    WR -->|"draft"| GC{"placeholder and<br/>grounding checks"}
    GC -->|"passed"| JD{"LLM judge"}
    JD -->|"PASS, or FLAG with<br/>warning judge_flagged"| DR["draft_ready"]
    JD -->|"FAIL, budget left"| WR
    WR -.->|"provider error, budget used up"| UNA["llm_unavailable, with reason code"]
    GC -.->|"unknown placeholder, unsupported claim"| UNA
    JD -.->|"FAIL again, or judge error:<br/>fails closed"| UNA
```

Design points and their reasons:

- **Retrieval does not depend on the predicted intent** ([ADR-0005](../decisions/0005-intent-independent-retrieval.md)). A wrong intent cannot hide the right document. The intent distribution only reranks the candidates, and disagreement between the two signals lowers confidence and shows a warning.
- **Validity comes before ranking.** A KB document version that is not in effect at `as_of`, the time the customer asked, never becomes evidence for a claim (FR-02).
- **Window Voting for long messages.** Every window of a message is classified, and the windows are pooled with entropy weights. Why, how it was chosen, and what it costs: [Window Voting and entropy](#window-voting-and-entropy-in-the-intent-model).
- **Routing is data, not code.** Thresholds and lists live in a versioned routing configuration ([ADR-0025](../decisions/0025-routing-configuration-of-the-first-release.md), [ARCH-36](../rules/architecture.md#configuration)).
- **The authority flag comes only from rules**, never from the LLM: a sensitive intent with a significant probability or a sensitive term sets `requires_authority`, and only a manager can then send the reply ([contracts v1 design, Authority rule](../design/contracts-v1.md#authority-rule-fr-06)).
- **Two checks after the writer.** Deterministic rules check placeholders and citations first, and a runtime LLM judge then checks what the rules cannot see. Why: [The runtime LLM judge](#the-runtime-llm-judge).
- **One LLM budget.** The writer, the judge, and the regeneration share a budget of at most 10 s. When it runs out, the draft is `llm_unavailable` and staff work manually (NFR-07, [ai-service README, LLM call](../../ai-service/README.md#llm-call)).

Known gaps of the served pipeline, such as the uncalibrated softmax scores of the intent model and the untuned routing values, are listed in [ai-service README, Known limits](../../ai-service/README.md#known-limits).

## Window Voting and entropy in the intent model

### The problem

The intent model `fit3-v19` is a DistilBERT classifier that reads at most 64 tokens and learned on short Bitext messages ([ADR-0036](../decisions/0036-intent-model-fit3-v19-release.md)). A real support message is often longer: a greeting, some context about the order, and then the request. Before Window Voting, `ai-service` cut the message after 64 tokens (head truncation, `raw_head`). The request could fall after the cut, or be diluted by the sentences around it, and the routing then saw the wrong intent or a wrong authority flag ([Window Voting design, Summary](../design/window-voting.md#summary)).

### How the solution evolved

```mermaid
flowchart LR
    A["Head truncation:<br/>first 64 tokens only"] -->|"long messages lose the request"| B["Adaptive span masking<br/>(2026-11-30): FastText entropy<br/>sets how much to mask"]
    B -->|"replaced on 2026-12-02"| C["Window Voting:<br/>classify every window,<br/>pool by entropy weight"]
    C -->|"vague sensitive window diluted<br/>in long messages"| D["Window Voting revision<br/>(2026-12-03): authority reads<br/>the highest window peak"]
```

1. **Adaptive span masking.** The first runtime answer, merged in commit `3f02e1c` on 2026-11-30, edited the message before DistilBERT read it. An auxiliary FastText model computed the normalized entropy of the message, H / ln 46, to decide *how much* to mask (a rate from 0.10 to 0.30, and no masking above 0.85), and a leave-one-out importance of each token to decide *which* spans to mask. Fixed rules protected negations, placeholders, order words, and action verbs. It needed a second model artifact of 383 MB, new contract fields for its execution record, and a migration in `backend`.
2. **Window Voting.** Commit `bae0e0d` on 2026-12-02 removed context masking, adaptive masking, and the FastText scorer, and replaced them with Window Voting. Its design goals state what changed in approach: every token of the message reaches the model, the message is never edited, a message of one window gives exactly the result of head truncation, and nothing new is trained or versioned ([Window Voting design, Goals](../design/window-voting.md#goals)).
3. **The revision of the authority check.** On 2026-12-03 the authority check moved from the pooled distribution to the highest probability of each sensitive intent in any window ([Window Voting design, Revision](../design/window-voting.md#revision-authority-check-over-windows)).

### How Window Voting works

The message is split into sentences, and a sentence longer than 36 tokens into windows of 24 tokens, one every 12 tokens. Each window is classified on its own, and the window distributions are averaged with entropy weights ([Window Voting guide](../features/window-voting.md)). The weights, the architecture, the tokenizer, and `max_length` of the model do not change, nor does the `IntentClassifier` port.

### What entropy does and why it is needed

Entropy measures how unsure the model is about one window. For the 46 intent probabilities *p* of a window:

```text
H(window)      = - Σ p_i × ln(p_i)            0 when one intent has all the probability,
                                               ln 46 ≈ 3.83 when all 46 are equal
weight(window) = exp(-2 × H(window))
P(intent)      = Σ weight × p_window(intent) / Σ weight
```

[`window_voting.py`](../../ai-service/app/intent/domain/window_voting.py) implements these three lines. They solve the problem of a plain average:

- **Sentences without a request should not vote.** A greeting, a thank-you, or a sentence of order context gives an unsure distribution, spread over many intents. With a plain mean, three such sentences outweigh the one sentence that states the request. With the entropy weight, a fully unsure window weighs exp(-7.66), about 0.0005 of a fully confident window, so the sentence that states the request decides the intent.
- **No extra model.** The weight comes from the output of the model itself. Adaptive masking needed FastText to estimate the same uncertainty.
- **The sharpness 2 is fixed.** It was set with the window sizes on development data, before the evaluation sets were scored, and changing it needs a new evaluation ([Window Voting design](../design/window-voting.md#design), DATA-57).

Entropy does not set the confidence band shown to staff: the band still uses τ and δ on the pooled distribution ([ai-service README, Routing](../../ai-service/README.md#routing)). The scores are uncalibrated softmax, so the weight ranks windows by sureness, not by a true probability ([Known limits](../../ai-service/README.md#known-limits)).

### Why the authority check reads window peaks

The entropy weight has one side effect. A customer often states a sensitive request vaguely, such as a refund they hint at, and that window is unsure, so pooling makes it count very little. The longer the message, the more often the pooled check lost the authority flag (FR-06). Since 2026-12-03, the model half of the authority check takes, for each sensitive intent, the higher of its pooled probability and its highest probability in any window. The intent, its confidence, τ, δ, and the rerank still read the pooled distribution.

Measured on the validation sets, with each of the 82 sensitive messages joined to *k* filler messages ([Window Voting design, Revision](../design/window-voting.md#revision-authority-check-over-windows)):

| Sensitive message flagged, of 82 | *k* = 0 | *k* = 3 | *k* = 12 |
|---|---|---|---|
| Pooled check | 78 | 62 | 43 |
| Highest window peak (chosen) | 78 | 78 | 80 |
| Noisy-OR over windows | 78 | 80 | 81 |
| False flags on 200 filler-only messages: peak / noisy-OR | 2 / 2 | 8 / 16 | 12 / 87 |

Noisy-OR flags one to three more sensitive messages, but its false flags grow with the length of the message, so the window peak was chosen. The cost is more tickets for managers: 4 to 15 of 200 messages that are not sensitive, against 0 to 2 for the pooled check. The team accepted this load on 2026-12-03, because a missed authority flag weakens a guardrail and an extra flag only adds a review.

### Evidence for Window Voting

Measured on 2026-12-02 with `fit3-v19`, on synthetic data only ([Window Voting design, Evaluation](../design/window-voting.md#evaluation)):

| Head truncation → Window Voting | ACM-240 | Long-tail set (184) | Hard set (112 with a clear intent) |
|---|---|---|---|
| Accuracy | 42.5% → 62.9% | 30.4% → 67.9% | 50.9% → 51.8% |
| Wins / losses | 57 / 8 | 71 / 2 | 1 / 0 |
| Wrong at 0.95 or more | 3 → 5 | 5 → 11 | 7 → 7 |
| Latency p50 / p95, ms | 52 / 54 → 61 / 103 | 52 / 54 → 68 / 74 | 52 / 53 → 52 / 53 |

The other truncations tried, `tail_64` and `head_tail_guarded`, reached 55.0% and 57.9% on ACM-240, and 28.3% and 31.5% on the long-tail set. Two costs stay open: more wrong predictions pass 0.95, so τ and δ must be tuned again for the pooled distribution, and the sets were seen by the research that chose the method, so an independent set is still needed ([Window Voting design, Open questions](../design/window-voting.md#open-questions)).

## The runtime LLM judge

### Why a judge is needed

The deterministic checks in [`grounding.py`](../../ai-service/app/suggestions/domain/grounding.py) verify that every citation names a real source, that no placeholder leaks, and that order facts match exactly. An audit of these checks found five failures that rules cannot see ([runtime LLM judge design, Background](../design/runtime-llm-evaluator.md#background)):

1. A draft that cites a KB snippet but contradicts or misstates it.
2. A factual claim that the commitment patterns (amounts, periods, refund and fee terms) do not match.
3. A draft that answers another intent, or leaves out a condition of eligibility.
4. Two paragraphs that contradict each other or the order facts.
5. A promise of a refund or a policy exception on a ticket that requires authority (FR-06).

These are the failures that NFR-04 (at least 90% of claims supported) and the guardrail "never guess" are about, so a semantic check was added after the rules.

### How the judge is designed, and why

| Choice | Reason | Rejected option |
|---|---|---|
| The judge runs **after** the rule checks, never in place of them | Rules are exact, free, and need no network; a draft with a leaked placeholder never reaches an LLM again | Replace the rules with the judge: loses the exact checks of placeholders, order facts, and citation IDs (SEC-06) |
| Five scores (`factual_grounding`, `intent_alignment`, `completeness`, `consistency`, `policy_compliance`), with **critical gates** in domain code: a score of `factual_grounding` or `policy_compliance` below 0.7, or a critical policy violation, forces `FAIL` | A high score on style can never compensate for an unsupported or non-compliant claim | A single averaged score |
| At most **one regeneration** after `FAIL`, with the issues as feedback, and only when 4 000 ms of the budget remain | Fixes a draft that is close, without loops | Unlimited retries |
| **One shared budget** of 10 s for the writer, the judge, and the regeneration | Keeps NFR-07 and the 12 s p95 of NFR-08 | One budget per call: up to 40 s |
| The judge **fails closed**: a timeout or an invalid answer discards the draft | A draft that was not checked is never shown as checked | Show the draft when the judge fails |
| `FLAG` keeps the draft with the warning `judge_flagged`; a final `FAIL` gives `judge_rejected`; both are new reason codes in the contract, not new statuses | Staff see why, reports stay honest, and the change is compatible | Reuse `signal_disagreement`; add statuses `flagged` and `rejected` (a breaking change) |

### Alignment of the judge with the writer

A local run of one refund request, 16 times, showed that drafts for tickets that require authority rarely reached staff: the writer wrote supporting information for a manager, as its prompt for authority says, while the judge graded every draft as a reply to the customer and rejected it, and the rejection was reported as `grounding_failed` ([judge alignment design, Background](../design/judge-alignment-and-honest-outcomes.md#background)). The fix put the judge instructions in the release as `judge-system.txt` of the prompts `grounded-v5`, versioned with the writer prompts, and reports a final rejection as `judge_rejected`.

### What the judge does not do

The judge is a second opinion from an LLM, not a proof. Neither the rules nor the judge prove that a source supports a claim, so staff still verify every claim before sending (FR-04). The judge never sets `requires_authority`, never sends anything, and reads only masked text (SEC-06). Window Voting, the judge, and the developer details shipped with the `fit3-v19` release, and they are served only with a release whose offline evaluation gate ran on code that holds them ([ADR-0038](../decisions/0038-ai-service-changes-with-the-fit3-v19-release.md)).

## Data ownership and privacy boundary

Each piece of data has one owner ([ADR-0001, Data ownership](../decisions/0001-system-architecture.md#data-ownership)), and components never share a database or a file location ([ARCH-03](../rules/architecture.md#component-boundaries)).

| Data | Owner and store |
|---|---|
| Accounts, sessions, tickets, messages, suggestions, jobs, decisions, replies | `backend`, PostgreSQL |
| Pipeline trace and judge evaluation of each draft | `backend`, PostgreSQL, with the suggestion; shown only in dev mode ([developer observability design](../design/developer-observability.md)) |
| Simulated orders, shipments, refunds, products | `backend`, PostgreSQL, behind the `CommerceGateway` port ([ADR-0013](../decisions/0013-shop-demo-with-read-only-catalog.md), [ADR-0040](../decisions/0040-shared-order-file-as-the-source-of-the-commerce-seed.md)) |
| Pseudonym maps | `backend`, PostgreSQL, read only by its pseudonymization module |
| Audit log | `backend`, PostgreSQL, insert-only |
| KB versions, mapping, index, intent model, prompts, routing configuration | Versioned files in a release archive that `ai-service` loads ([ADR-0030](../decisions/0030-release-archives-and-the-modal-function-of-ai-service.md)) |

Personal data crosses the boundary of `backend` only as placeholders ([ADR-0010](../decisions/0010-pseudonymization-and-egress-control.md)):

1. `backend` replaces personal data with numbered pseudonyms such as `[ORDER_ID_1]` and stores the map. It knows the exact values of the ticket, so it detects them first, then patterns, then names and addresses with a named-entity model and rules ([ADR-0029](../decisions/0029-rule-based-detectors-and-a-pre-send-check.md)).
2. A pre-send check reads the result. If a known value is still visible, or any detector fails, nothing is sent and the ticket is handled manually (`pseudonymization_failed`).
3. `ai-service` masks any pattern still present (`[EMAIL]`) before the LLM call. Its one egress module creates every outbound client, each bound to its own host list: the LLM client reaches only the Gemini host, and the telemetry client only the telemetry host ([ADR-0039](../decisions/0039-telemetry-export-from-ai-service.md)).
4. Telemetry carries only allow-listed attributes of Internal data, never a message, a prompt, or a draft ([LOG-29](../rules/logging-and-observability.md#privacy-in-telemetry)).
5. `backend` stores AI text with its placeholders and restores the pseudonyms only when staff read it.

## Runtime and deployment

The runtime rules hold on any platform ([ADR-0011](../decisions/0011-deployment-and-runtime-topology.md)). The demo runs on free plans ([ADR-0016](../decisions/0016-hosting-on-free-tiers.md), [ADR-0018](../decisions/0018-hosting-of-ai-service-on-modal.md)).

```mermaid
flowchart LR
    B(["browser"]) -->|"HTTPS: static files"| PAGES["Cloudflare Pages: frontend build"]
    B -->|"HTTPS: /v1/*, /health/*"| FN["Pages Function: ingress, 64 KiB body limit"]
    FN -->|"same request"| BE["Render: backend, one replica,<br/>workers in the web process"]
    FN -.->|"backend unreachable: 502; too slow: 504"| B
    BE -->|"SQL, session pooler"| DB[("Supabase PostgreSQL 17")]
    BE -->|"HTTPS, service token"| AI["Modal: ai-service,<br/>scales to zero"]
    AI -->|"HTTPS, allow-listed host"| LLM["Gemini API"]
    UR["UptimeRobot"] -->|"HEAD /health/ready every 5 minutes"| BE
    GH["GitHub Actions"] -->|"migrate, then deploy hook, after a merge into main"| BE
```

| Rule | Reason | Source |
|---|---|---|
| `backend` replicas keep no state; all shared state is in PostgreSQL | Any replica can serve any request, and a restart loses nothing | [ADR-0011, `backend` replicas](../decisions/0011-deployment-and-runtime-topology.md#backend-replicas) |
| The suggestion job queue is a PostgreSQL table claimed with `FOR UPDATE SKIP LOCKED` and leases | At-least-once processing without a broker; a late or duplicate result is discarded | [ADR-0011, Suggestion job queue](../decisions/0011-deployment-and-runtime-topology.md#suggestion-job-queue) |
| Every replica of `ai-service` loads the same release manifest | Every suggestion is reproducible from its `release_id` | [ADR-0011](../decisions/0011-deployment-and-runtime-topology.md), [DATA-56](../rules/data-and-ml.md#models-and-artifacts) |
| `frontend` and `/v1` share one origin through the Pages Function | No CORS, and the session cookie stays `SameSite=Strict` | [ADR-0016](../decisions/0016-hosting-on-free-tiers.md), [ADR-0009](../decisions/0009-demo-accounts-and-cookie-sessions.md) |
| Migrations run once before a deploy, never at replica startup | Two replicas never migrate at the same time | [ADR-0035](../decisions/0035-automatic-deploy-after-a-merge-into-main.md) |
| A release is published only after the offline evaluation gate passes, and the pinned file names the release in use | A model, KB, prompt, or pipeline change cannot reach users without evidence | [ADR-0030](../decisions/0030-release-archives-and-the-modal-function-of-ai-service.md), [ADR-0038](../decisions/0038-ai-service-changes-with-the-fit3-v19-release.md), [DATA-57](../rules/data-and-ml.md#models-and-artifacts) |
| A telemetry export never fails or delays a request; a failed batch is dropped | Observability must not reduce reliability | [ADR-0039](../decisions/0039-telemetry-export-from-ai-service.md) |

The local run starts the same components with Docker Compose, and a local `otel-lgtm` container receives their telemetry ([local run guide](../guides/local-run.md)).

## Failure handling

Every failure of the AI path degrades to manual handling. Sign-in, reading tickets, and manual replies keep working ([errors and reliability rules](../rules/errors-and-reliability.md#required-behavior-per-failure)).

| Failure | What the system does | Reason code |
|---|---|---|
| Pseudonymization fails or a value is left | `ai-service` is not called; both parts unavailable | `pseudonymization_failed` |
| `ai-service` unreachable, times out, or answers outside the contract | `backend` retries once only after a connection error, `502`, or `503`, never after a timeout; then the part is unavailable | `ai_service_unavailable` |
| A worker crashes during a job | The lease expires and another worker claims the job, up to the maximum attempts | `ai_service_unavailable` when attempts run out |
| Low confidence, out-of-scope intent, missing, expired, or conflicting evidence | No LLM call; staff confirm or choose the intent | `abstained` with its reason code ([ESC-01 to ESC-05](../product/requirements.md#41-escalation-and-fallback-rules)) |
| LLM error, rate limit, or budget used up | No draft; staff can ask for a retry | `llm_unavailable`, `budget_exceeded` |
| LLM output with an unknown placeholder, or a claim without support | No draft; staff can ask for a retry | `llm_invalid_output`, `grounding_failed` |
| The judge rejects the draft and its one regeneration, or the judge call fails | No draft; the judge fails closed | `judge_rejected`, or the code of the failed call |
| The telemetry host is unreachable | The batch is dropped; the request is not affected | — |
| A write is retried by the client | The same `Idempotency-Key` returns the first result | — |

## Key design decisions

Each row is one decision, the options it rejected, and what it costs. The full reasoning is in the linked ADR or design.

| Decision | Rejected options | Why | Cost | Source |
|---|---|---|---|---|
| Three components behind two contracts | Modular monolith; two components | Four people work in parallel against mocks; the send path and the LLM key each live in one place | Contracts and mocks come before features; one extra network hop | [ADR-0001](../decisions/0001-system-architecture.md) |
| Hexagonal architecture (ports and adapters) inside `backend` and `ai-service`, checked by import-linter | Business code that calls FastAPI, SQLAlchemy, the Gemini SDK, or PyTorch directly (forbidden by ARCH-11) | Safety rules testable with fakes; providers replaceable by one adapter; the gate runs the served pipeline | More files and indirection; one fake per port | [Architecture rules](../rules/architecture.md#layers) |
| REST with OpenAPI 3.1; abstention and escalation are `200` with a status and reason codes | gRPC; GraphQL | The best contract-first tooling for Python and TypeScript, callable from the browser; gRPC speed does not matter next to an LLM call | No built-in streaming; types are only as strict as the schemas | [ADR-0004](../decisions/0004-api-conventions.md) |
| Retrieval by content, reranked with the intent distribution | Filter by the predicted intent; content only | A wrong intent cannot remove the right document, and disagreement becomes a warning | Two signals to combine, and λ to tune | [ADR-0005](../decisions/0005-intent-independent-retrieval.md) |
| Pseudonymization in `backend`, masks in `ai-service`, egress allow-list | Masking only in `ai-service`; a separate pseudonymization service | Raw personal data never leaves `backend`, and drafts can still name the order | A detector and a map to maintain; a failure blocks the AI for that ticket | [ADR-0010](../decisions/0010-pseudonymization-and-egress-control.md), [ADR-0029](../decisions/0029-rule-based-detectors-and-a-pre-send-check.md) |
| Stateless `backend` replicas, PostgreSQL for all shared state, job queue with leases, no cache | Stateful processes; the full topology of the specification (gateway, Redis, broker, four AI services) | A restart loses nothing, and the rules hold with one replica or several; Redis, a broker, and a gateway add failure modes without a measured need | Workers poll the queue; one database carries all state | [ADR-0011](../decisions/0011-deployment-and-runtime-topology.md) |
| Seeded demo accounts with server-side cookie sessions | Bearer tokens such as JWT; a role picker without passwords; an external identity provider | A session can be revoked at once and is invisible to JavaScript | `backend` owns session storage and expiry; not production-grade authentication | [ADR-0009](../decisions/0009-demo-accounts-and-cookie-sessions.md) |
| Four roles: `customer`, `staff`, `manager`, and an `admin` limited to accounts | No admin role; an admin that switches versions from a screen; an admin superuser | Managers hold the authority of FR-06, and the admin never sees customer data | Versions change only through a release and a redeploy | [ADR-0012](../decisions/0012-roles-v1.md) |
| Server-sent events for suggestion progress | Polling every 30 s; PostgreSQL LISTEN/NOTIFY; long polling; WebSockets | Staff see the analysis and the draft as soon as each is stored, without a shared publish-subscribe channel | A re-read every 1 000 ms per open stream | [ADR-0022](../decisions/0022-server-sent-events-for-suggestion-progress.md) |
| Versioned assets named by one release manifest, published as one archive after the gate | One asset per file with a required token; a Modal ASGI function | Reproducible suggestions; one upload per release; `ai-service` starts the same way in CI, locally, and on Modal | A whole archive per download; a new release ID for every change | [ADR-0030](../decisions/0030-release-archives-and-the-modal-function-of-ai-service.md) |
| Window Voting with entropy-weighted pooling | Head truncation; `tail_64`; `head_tail_guarded`; FastText adaptive span masking | Every token reaches the model, the message is never edited, no second model; accuracy 42.5% → 62.9% on ACM-240 | More confident errors until τ and δ are tuned again; p95 latency up to 103 ms | [Window Voting design](../design/window-voting.md) |
| Authority check on the highest window peak | Pooled check; noisy-OR; a larger weight for sensitive windows | Length can no longer hide a vague sensitive request (78 of 82 flagged at 12 fillers, against 43) | 4 to 15 false flags of 200, accepted by the team | [Window Voting design, Revision](../design/window-voting.md#revision-authority-check-over-windows) |
| A runtime LLM judge after the rule checks, with critical gates, one regeneration, and fail-closed | No semantic check; a judge in place of the rules; one budget per call | Catches contradictions, unsupported claims, and promises that the rules cannot see (NFR-04, FR-06) | Up to two more LLM calls inside the same 10 s budget; more requests end without a draft | [runtime LLM judge design](../design/runtime-llm-evaluator.md), [judge alignment design](../design/judge-alignment-and-honest-outcomes.md) |
| Window Voting, the runtime judge, and developer details ship with the `fit3-v19` release | Split them into later pull requests; leave ADR-0036 out of step with the code | What is served matches the accepted decisions, and the gate runs on the code that is served | A rollback of the code needs a revert and a redeploy, not only an older release | [ADR-0038](../decisions/0038-ai-service-changes-with-the-fit3-v19-release.md) |
| `ai-service` exports spans, metrics, and logs through its egress module | No export; spans and metrics only; the standard OTLP exporter with its own connection | One trace covers the pipeline steps, and no outbound connection bypasses the allow-list | More code in the egress module; logs need redaction | [ADR-0039](../decisions/0039-telemetry-export-from-ai-service.md) |
| Free hosting: Cloudflare Pages with a same-origin proxy, Render, Supabase, Modal | Migrations at Render start; CORS instead of a proxy; one AWS EC2 host with Docker Compose | No hosting cost for the demo | Cold starts, one `backend` replica, platform limits | [ADR-0016](../decisions/0016-hosting-on-free-tiers.md), [ADR-0018](../decisions/0018-hosting-of-ai-service-on-modal.md) |

## From the initial specification to the built system

The first architecture of the specification had a load balancer, an API gateway with JWT, separate inference and retrieval services, a Redis cache, and a token vault. [ADR-0011, Mapping from the specification](../decisions/0011-deployment-and-runtime-topology.md#mapping-from-the-specification) shows where each block lives now, and [Deviations from the specification](../decisions/0011-deployment-and-runtime-topology.md#deviations-from-the-specification) gives the reason for each change. In short, every block became a feature module, a PostgreSQL table, or a rule of the ingress, and nothing that the requirements need was removed.

## Open questions

- The per-client rate limit of the ingress is not enforced yet, and whether `backend` accepts only requests that come through the Pages Function is not decided ([ADR-0016, Open questions](../decisions/0016-hosting-on-free-tiers.md#open-questions)).
- The hosted telemetry of the demo, Grafana Cloud, is not set up yet ([deploy README](../../deploy/README.md)).
- The intent model reports uncalibrated scores, while FR-01 asks for a calibrated confidence ([ai-service README, Known limits](../../ai-service/README.md#known-limits)).
- The measurement that compared Window Voting with adaptive span masking before the switch on 2026-12-02 is not recorded in the repository. It belongs in the [Window Voting design](../design/window-voting.md#alternatives-considered), with its data and run record (DATA-30).
- τ, δ, and the sensitive-intent threshold are not tuned yet for the pooled distribution ([Window Voting design, Open questions](../design/window-voting.md#open-questions)).
- Star ratings of support replies are proposed and not decided ([ADR-0041](../decisions/0041-star-ratings-of-support-replies.md), Proposed).
