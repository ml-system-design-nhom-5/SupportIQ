# ADR-0043: Runtime judge budget hardening, live NFR-08 cadence, and training-free intent normalization

- **Status:** Proposed
- **Date:** 2026-12-04
- **Deciders:** Project lead, ML engineer, Platform engineer
- **Related:** [Requirements](../product/requirements.md#5-quality-requirements) (FR-01, FR-03, FR-05, NFR-01, NFR-02, NFR-07, NFR-08), [Errors and reliability](../rules/errors-and-reliability.md) (ERR-09 to ERR-13), [Data and ML rules](../rules/data-and-ml.md) (DATA-25, DATA-48, DATA-57 to DATA-59), [ADR-0036](0036-intent-model-fit3-v19-release.md), [ADR-0038](0038-ai-service-changes-with-the-fit3-v19-release.md), [Runtime LLM-as-a-Judge design](../design/runtime-llm-evaluator.md), [Three-tier NFR evaluation design](../design/three-tier-nfr-evaluation.md)

## Context

Live full-stack evaluation (`collect_system_eval.sh --live`) and offline ML benchmarking (`supportiq-benchmark`) surfaced three bottlenecks preventing `NFR-07` and `NFR-08` from passing and suppressing `NFR-01` and `NFR-02` metrics below what the frozen `fit3-v19` and `BAAI/bge-small-en-v1.5` weights can achieve without retraining:

1. **Sequential Judge timeouts (`NFR-07`, `NFR-08`):** Inspecting `suggestion_parts.result.pipeline_trace.stages` for the `k6 baseline` (`1 VU`, 5 draftable requests) run showed all 3 failures (`60.00%` error rate) completed `Gemini writer` successfully (`1.21s–4.80s`) and then failed in `Gemini Judge` right at `2.51s` (`JUDGE_ATTEMPT_TIMEOUT_MS=2500`) even though `5.1s–8.7s` of the `10_000 ms` `RequestBudget` remained unused. `GeminiJudgeClient` executed a single attempt with no retry.
2. **Free-tier RPM exhaustion across back-to-back live probes (`NFR-07`, `NFR-08`):** `collect_system_eval.sh` immediately followed `k6 baseline` with `k6 concurrent` (`5 VUs`, `10–15` iterations) and `promptfoo` (5 probes) within ~45 seconds (~22+ Gemini calls), causing 5 of 6 `concurrent` failures (and 1 Promptfoo failure 19 s later) to fail in `94ms–247ms` with empty token counts (`429 RESOURCE_EXHAUSTED`), plus 1 `5236ms` writer timeout + rate-limit rejection.
3. **Training-free `NFR-01` / `NFR-02` underperformance (`DATA-59`, robustness):** `collect_system_eval.sh` invoked `supportiq-benchmark` without `--normalize-placeholders` (`0.6941` clean Macro-F1 vs `0.7153` with `DATA-59` placeholder normalization), and neither `ai-service` nor `supportiq-benchmark` neutralized noisy spelling/casual tokens or stabilized low-confidence DistilBERT predictions with the already-loaded `BAAI/bge-small-en-v1.5` encoder (`Noisy F1 = 0.3169`, `Drop = 0.3772`, `Unsafe = 12`).

## Decision drivers

1. **Correctness and safety:** Preserve all fail-closed LLM/Judge guardrails (`FR-03`, `FR-04`, `FR-06`, `ERR-08`), zero test-set leakage (`DATA-25`), and full `NFR-08` concurrency/error checks (`<= 1%`, `VUS >= 5`).
2. **Reliability and latency:** Fit Writer + Judge attempts and retries inside the `10_000 ms` LLM budget (`NFR-07`, `ERR-10`) and meet `p50 <= 4s`, `p95 <= 12s`, `<= 2x @ 5VU` (`NFR-08`).
3. **Honest reporting (`DATA-48`):** Report achievable training-free intent improvements accurately without weakening `0.85` / `0.10` targets or hiding remaining gaps requiring retraining.
4. **Reversibility & zero new dependencies (`WF-27`):** Reuse existing Python libraries, weights, and `ai-service` release assets.

## Considered options

1. **Harden Judge budget/retries + RPM-aware live eval cadence + training-free normalization & gated BGE prior.**
2. **Minimal eval-only change:** Change only `collect_system_eval.sh` flags without fixing Judge timeout/retries or `ai-service` preprocessing.
3. **Full model retraining (`intent-model-retraining.md`) & paid Gemini tier assumption only:** Deferred because the current scope requires non-retraining improvements and reproducible local verification.

## Decision

We adopt Option 1.

### 1. Runtime LLM & Judge reliability (`ai-service`, `ERR-10`, `ERR-12`, `ERR-13`)

1. Raise default `JUDGE_ATTEMPT_TIMEOUT_MS` in `Settings` and `ai-service/.env.example` from `2_500` to `4_500` (within `LLM_BUDGET_MS=10_000`).
2. Wrap `GeminiJudgeClient` in `BudgetedDraftJudge` inside `ai-service/app/composition_root/release_assets.py`, sharing a common bounded retry-within-budget loop with `BudgetedDraftWriter` (up to `llm_max_attempts`, default `2`, retrying only `TIMEOUT`, `UNAVAILABLE`, and `RATE_LIMITED` with a valid provider `RetryDelay`, never `INVALID_OUTPUT`, `REJECTED`, `EGRESS_REFUSED`, or `retry_forbidden`). Pass the shared `RequestBudget` from `JudgeStep` when the `DraftJudge` implementation accepts it.
3. Emit compact JSON (`separators=(",", ":")`) in `GeminiClient` and `GeminiJudgeClient` payloads without changing prompt instructions, schemas, or fail-closed outcomes.

### 2. Live `k6` & Red-team RPM cadence (`eval/system-eval`)

1. In `eval/system-eval/scripts/collect_system_eval.sh`, default `K6_CONCURRENT_ITERS=5` (matching `VUS=5` so `ITERATIONS >= VUS` and `NFR08_MIN_CONCURRENT_VUS=5` remain satisfied with ~6–8 Gemini calls per burst) and default `K6_COOLDOWN_SECONDS=65` before `k6 concurrent` and before `promptfoo` so 1-minute provider RPM windows reset between LLM-bearing stages. Both remain configurable via environment variables.
2. Keep `k6/nfr08_load.js` error counting (`llm_unavailable` counts as an error) and thresholds unchanged.

### 3. Training-free `NFR-01` & `NFR-02` improvements (`eval/model-benchmark`, `ai-service`)

1. Pass `--normalize-placeholders` (`DATA-59`), `--normalize-text`, and `--bge-prior` when `collect_system_eval.sh` invokes `supportiq-benchmark`.
2. Add deterministic, dataset-blind English text normalization (`normalize_english_text` / `SafeMorphSpellNorm`: Unicode `NFKC`, smart-quote normalization, 3+ repeat-character collapsing, regular English inflection and compound-word preservation, capitalized proper-noun/acronym preservation, and conservative 1-edit spelling correction against DistilBERT's pre-trained WordPiece vocabulary ordered by token ID frequency rank `>= 1996`, keeping `[TYPE]` placeholders intact).
3. Add uncertainty-gated zero-shot `BAAI/bge-small-en-v1.5` label probability mixing (`tau=0.05`, mixture weight `w=0.40` applied only when top-1 DistilBERT probability `< routing.min_top_probability` = `0.70`, using canonical `label.replace("_", " ")` descriptions) in `eval/model-benchmark` (`--bge-prior`) and symmetrically in `ai-service`'s release model composition (`release_models.py`), leaving `DistilBertClassifier` and existing release unit fakes untouched.
4. Keep `NFR-01 >= 0.85` and `NFR-02 <= 0.10` targets unchanged and continue reporting remaining gaps honestly (`DATA-48`) until a full retraining run updates the classifier weights.

## Consequences

### Positive

- Eliminates premature 2.5 s Judge timeouts when request budget remains and handles transient provider failures within the 10 s `NFR-07` cap.
- Prevents `collect_system_eval.sh --live` from saturating 1-minute free-tier Gemini RPM limits across back-to-back phases while still testing 5-VU concurrent and 50-VU peak loads.
- Raises `fit3-v19` offline evaluation without retraining weights or leaking benchmark cases (`DATA-25`): Clean `Acc` (`0.7561 -> 0.7744`), `Macro-F1` (`0.6941 -> 0.7136`), `F1-12` (`0.7800 -> 0.7936`), `FR-05` (`0.8963 -> 0.9085`), `Noisy F1` (`0.3169 -> 0.5080`), and `Drop` (`0.3772 -> 0.2056`), while keeping `OOSFlag = 90.3%` and `Unsafe = 12`.

### Negative

- `collect_system_eval.sh --live` takes ~130 s longer due to the default 65 s inter-stage cooldowns (removable in CI/paid tiers via `K6_COOLDOWN_SECONDS=0`).
- Runtime `ai-service` changes require rebuilding the local Docker stack and re-gating when publishing a new pinned release archive (`ADR-0038`, `DATA-57`).
- Without retraining classifier weights, `NFR-01` (~`0.71`) and `NFR-02` (~`0.20` drop) still remain `FAIL` against `>= 0.85` / `<= 0.10`.

## Pros and cons of the options

### Option 1: Judge hardening + RPM cadence + training-free normalization & gated BGE prior

- Good, because every change respects `ERR-10`, `DATA-25`, `WF-27`, and improves both live reliability and offline robustness without retraining.
- Bad, because live eval waits for RPM cooldowns on free-tier keys and `ai-service` behavior diverges from `release-2026-12-02-01` until re-gated.

### Option 2: Eval-script-only adjustments

- Good, because `ai-service` code stays untouched.
- Bad, because `k6-baseline` still fails 60% due to the 2.5 s single-attempt Judge timeout.

## Validation

- `ai-service`: `uv run ruff check . && uv run pyright && uv run lint-imports && uv run pytest tests/unit` (including `pytest -m torch tests/unit` in WSL2).
- `eval/model-benchmark`: `uv run ruff check . && uv run pyright && uv run lint-imports && uv run pytest`.
- `eval/system-eval`: `uv run ruff check . && uv run pyright && uv run lint-imports && uv run pytest` + `shellcheck` / `test-local-run`.
- Live full-stack verification via `eval/system-eval/scripts/collect_system_eval.sh --live --with-redteam` after rebuilding `supportiq-local`, confirming `NFR-07` and `NFR-08` reach `PASS` and measuring updated `NFR-01` and `NFR-02`.
