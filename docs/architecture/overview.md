# Runtime architecture overview

> **Status:** Active · **Owner:** team · **Last reviewed:** 2026-11-30

This document describes the live runtime architecture of SupportIQ after adding `fit3-v19` intent normalization, runtime adaptive span masking, the runtime LLM-as-a-Judge evaluator, and developer observability. It is intended for developers who need to understand how the pipeline runs end to end, where each feature lives, and how components communicate.

## System topology

SupportIQ preserves the three-component boundary defined in [ADR-0001](../decisions/0001-system-architecture.md). `frontend` talks only to `backend`, `backend` talks to `ai-service` over the versioned OpenAPI contract using pseudonymized text, and `ai-service` calls only the allow-listed Gemini `generateContent` endpoint.

```mermaid
flowchart LR
    Staff(["Staff / Manager"]) -->|"/console"| FE["frontend"]
    FE -->|"GET /v1/.../developer-details"| BE["backend"]
    BE -->|"SQL (r0004_adaptive_masking)"| DB[("PostgreSQL")]
    BE -->|"POST /v1/drafts (pseudonymized text)"| AI["ai-service"]
    AI -->|"1. FastText LOO + span mask"| FT["AdaptiveMasking"]
    AI -->|"2. Intent classification"| DBERT["DistilBertClassifier"]
    AI -->|"3. KB retrieval"| RET["SemanticRetriever"]
    AI -->|"4. Draft & Judge (HTTPS)"| GEM["Gemini generateContent"]
```

## Runtime pipeline in `ai-service`

`ReleasePipeline` ([`release_pipeline.py`](../../ai-service/app/suggestions/application/release_pipeline.py)) orchestrates both `analyze()` and `draft()` using `asyncio.to_thread()` for blocking CPU and HTTP work.

```mermaid
sequenceDiagram
    participant RP as ReleasePipeline
    participant AM as AdaptiveMasking
    participant CLF as DistilBertClassifier
    participant RET as SemanticRetriever
    participant WR as BudgetedDraftWriter
    participant JG as GeminiJudgeClient

    RP->>AM: mask(request.message) via to_thread
    alt EXECUTED
        AM-->>RP: masked_text
    else FAILED / SKIPPED / NOT_CONFIGURED
        AM-->>RP: original request.message
    end
    RP->>CLF: classify(message_for_model) via to_thread
    CLF-->>RP: IntentDistribution
    RP->>RET: search(request.message) via to_thread
    RET-->>RP: KB matches
    Note over RP: requires_authority checks request.message (unmasked)
    alt routing == DRAFT
        RP->>WR: write(draft_request, budget) via to_thread
        WR-->>RP: WrittenDraft or UnanswerableRequest
        RP->>RP: check_draft (grounding & usage)
        RP->>JG: evaluate(judge_request, timeout) via to_thread
        alt FAIL on attempt 0 and budget >= judge_min_regen_remaining_ms
            RP->>WR: regenerate once with feedback
            RP->>JG: re-evaluate
        end
    end
    RP->>RP: build_pipeline_trace & build_judge_evaluation
```

## Concurrency and thread-pool model

- **Shared default executor:** `ReleasePipeline` schedules CPU-bound stages (`AdaptiveMasking.mask`, `DistilBertClassifier.classify`, `SemanticRetriever.search`) and blocking network I/O (`BudgetedDraftWriter.write`, `GeminiJudgeClient.evaluate`) on asyncio's default `ThreadPoolExecutor` (approximately 6 workers on the Modal `CPU_CORES=2.0` target in [`modal_app.py`](../../ai-service/modal_app.py)).
- **Known limitation:** CPU inference and Gemini HTTP calls share this executor without dedicated pool isolation. Local concurrency benchmarks on `AdaptiveMasking` (`c=1..10`) showed zero errors or timeouts, so executor isolation is deferred to keep runtime complexity minimal.

## Feature guides

| Feature | Purpose | Guide |
|---|---|---|
| Runtime adaptive span masking | Mask low-importance tokens with FastText before DistilBERT; fail closed to original text | [Adaptive span masking](../features/adaptive-span-masking.md) |
| Runtime LLM-as-a-Judge | Evaluate grounded drafts (`PASS`/`FLAG`/`FAIL`/`INSUFFICIENT`) and regenerate once on `FAIL` | [Runtime LLM judge](../features/runtime-llm-judge.md) |
| Developer observability | Persist and display `PipelineTrace`, `AdaptiveMaskingExecution`, and `JudgeEvaluation` | [Developer observability](../features/developer-observability.md) |
