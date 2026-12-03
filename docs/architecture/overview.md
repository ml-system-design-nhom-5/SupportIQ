# Runtime architecture overview

> **Status:** Active · **Owner:** team · **Last reviewed:** 2026-12-03

This document describes the live runtime architecture of SupportIQ after adding `fit3-v19` intent normalization, Window Voting, the runtime LLM-as-a-Judge evaluator, and developer observability. It is intended for developers who need to understand how the pipeline runs end to end, where each feature lives, and how components communicate.

## System topology

SupportIQ preserves the three-component boundary defined in [ADR-0001](../decisions/0001-system-architecture.md). `frontend` talks only to `backend`, `backend` talks to `ai-service` over the versioned OpenAPI contract using pseudonymized text, and `ai-service` calls only the allow-listed Gemini `generateContent` endpoint.

```mermaid
flowchart LR
    Staff(["Staff / Manager"]) -->|"/console"| FE["frontend"]
    FE -->|"GET /v1/.../developer-details"| BE["backend"]
    BE -->|"SQL"| DB[("PostgreSQL")]
    BE -->|"POST /v1/drafts (pseudonymized text)"| AI["ai-service"]
    AI -->|"1. Intent classification (Window Voting)"| DBERT["DistilBertClassifier"]
    AI -->|"2. KB retrieval"| RET["SemanticRetriever"]
    AI -->|"3. Draft & Judge (HTTPS)"| GEM["Gemini generateContent"]
```

## Runtime pipeline in `ai-service`

`ReleasePipeline` ([`release_pipeline.py`](../../ai-service/app/suggestions/application/release_pipeline.py)) orchestrates both `analyze()` and `draft()` using `asyncio.to_thread()` for blocking CPU and HTTP work.

```mermaid
sequenceDiagram
    participant RP as ReleasePipeline
    participant CLF as DistilBertClassifier
    participant RET as SemanticRetriever
    participant WR as BudgetedDraftWriter
    participant JG as GeminiJudgeClient

    RP->>CLF: classify(request.message) via to_thread
    CLF-->>RP: IntentDistribution
    RP->>RET: search(request.message) via to_thread
    RET-->>RP: KB matches
    Note over RP: requires_authority checks request.message
    alt routing == DRAFT
        RP->>WR: write(draft_request, budget) via to_thread
        WR-->>RP: WrittenDraft or UnanswerableRequest
        RP->>RP: check_placeholders, check_grounding (grounding & usage)
        RP->>JG: evaluate(judge_request, timeout) via to_thread
        alt FAIL on attempt 0 and budget >= judge_min_regen_remaining_ms
            RP->>WR: regenerate once with feedback
            RP->>JG: re-evaluate
        end
    end
    RP->>RP: build_pipeline_trace & build_judge_evaluation
```

## Concurrency and thread-pool model

- **Shared default executor:** `ReleasePipeline` schedules CPU-bound stages (`DistilBertClassifier.classify`, `SemanticRetriever.search`) and blocking network I/O (`BudgetedDraftWriter.write`, `GeminiJudgeClient.evaluate`) on asyncio's default `ThreadPoolExecutor` (approximately 6 workers on the Modal `CPU_CORES=2.0` target in [`modal_app.py`](../../ai-service/modal_app.py)).
- **Known limitation:** CPU inference and Gemini HTTP calls share this executor without dedicated pool isolation. Executor isolation is deferred to keep the runtime small.

## Feature guides

| Feature | Purpose | Guide |
|---|---|---|
| Window Voting | Classify every window of a message with DistilBERT and pool the distributions | [Window Voting](../features/window-voting.md) |
| Runtime LLM-as-a-Judge | Evaluate grounded drafts (`PASS`/`FLAG`/`FAIL`/`INSUFFICIENT`) and regenerate once on `FAIL` | [Runtime LLM judge design](../design/runtime-llm-evaluator.md) |
| Developer observability | Persist and display `PipelineTrace` and `JudgeEvaluation` | [Developer observability design](../design/developer-observability.md) |
