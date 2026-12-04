# Design: Decoupled ML, Retrieval, and Specialized-Tool System NFR Evaluation

- **Status:** Approved
- **Owner:** QA / ML / Platform engineers
- **Reviewers:** project lead
- **Last reviewed:** 2026-12-04
- **Related:** [Requirements](../product/requirements.md#5-quality-requirements) (FR-04, FR-06, FR-09, NFR-01 to NFR-08, NFR-11, CST-03), [ADR-0042](../decisions/0042-remove-nfr09-nfr10-from-system-eval.md), [ADR-0043](../decisions/0043-judge-budget-live-cadence-and-training-free-intent.md), [Model benchmark design](model-benchmark.md), [Retrieval eval design](retrieval-eval-nfr03.md), [Contracts v1 design](contracts-v1.md), [Repository checks](../guides/repository-checks.md#what-runs-where), [DATA-23, DATA-46, DATA-48](../rules/data-and-ml.md), [TEST-26](../rules/testing.md#guardrail-tests), [WF-27](../rules/workflow.md#dependencies)

## Summary

`supportiq-benchmark` currently mixes intent-classifier evaluation (Tables 1–2) with a partial "Table 3: 8-Dimension System Coverage" that omits `NFR-06`, `NFR-09`, and `NFR-10`. This design splits evaluation into three single-responsibility commands backed exclusively by **specialized measurement tools** without hardcoded fixtures or numbers:

1. **ML Evaluation (`supportiq-benchmark`):** Intent classification only (`NFR-01`, `NFR-02`, CPU model latency) — Tables 1 & 2 only (Table 3 and cross-cutting flags removed).
2. **Retrieval Evaluation (`supportiq-retrieval-eval`):** Dense retrieval & lifecycle validity only (`NFR-03`) — Tables A, B & C only.
3. **System Evaluation (`supportiq-system-eval`):** Full-stack 10-row System NFR Matrix (`NFR-01`..`NFR-08`, `NFR-11` + Safety; `NFR-09` and `NFR-10` removed per [ADR-0042](../decisions/0042-remove-nfr09-nfr10-from-system-eval.md)) aggregating native reports emitted by specialized tools (`k6`, `docker stats`, `pytest --junitxml`, `Schemathesis`, `gitleaks`, `pip-audit`/`pnpm audit`, `promptfoo`/`garak`, Playwright E2E). Non-automatable human requirements (`NFR-04` two-grader groundedness and `NFR-11` 30-ticket handling-time study) remain honestly `NOT_EVALUATED` (or `PARTIAL` if Playwright UI step tests ran).

## Goals and non-goals

### Goals

- Separate ML, Retrieval, and System evaluation into three independent CLIs with zero mixed tables.
- Measure every automatable NFR using specialized tools rather than custom loops or hardcoded values:
  - **`NFR-08` Performance, Concurrency & RAM:** [`k6`](https://grafana.com/docs/k6/) load script (`k6 --summary-export`) dynamically fetching available orders from `GET /v1/shop/orders` and reading external scenario JSONL paths via env vars (zero hardcoded order IDs/messages), plus `docker stats --no-stream --format json`.
  - **`NFR-05`, `NFR-06`, `NFR-07` Guardrails, Contract Fuzzing, Security & Reliability:** native `pytest --junitxml` reports (`guardrails/` suites in `backend` and `ai-service`), `Schemathesis` OpenAPI fuzz reports, `gitleaks` JSON, `pip-audit` / `pnpm audit` JSON, `supportiq-release` `gate-run.json`, and `promptfoo` / `garak` red-team reports.
  - **Honest Non-Automated Boundaries (`DATA-48`):** report `NOT_EVALUATED` for `NFR-04` (`Requires 2 human graders (DATA-46)`) and `NFR-11` (`Outside automated eval; requires >= 30 tickets manual study`), upgrading `NFR-11` to `PARTIAL` only when automated Playwright `<= 3` UI-action tests are provided.

### Non-goals

- Implementing custom HTTP load drivers, secret scanners, fuzzers, or LLM judges inside Python evaluation code.
- Adding human grading CSV/form builders or synthetic manual study files for `NFR-04` and `NFR-11`.
- Adding runtime dependencies or ML libraries (`torch`, `transformers`, `locust`, `garak`, `ragas`) into `supportiq-system-eval` (`WF-27`); specialized CLI tools execute externally and `eval/system-eval/` stays pure Python stdlib.
- Hardcoding credentials, account names, `ORD-*` IDs, or fallback metric scores, or reading `.env` / `.local-run/secrets.env` (`SEC-01`, `SEC-09`).

## Background

- The repository already standardizes on `pytest`, `Schemathesis`, `gitleaks`, `pip-audit`, `pnpm audit`, Playwright (`frontend/e2e/`), and `supportiq-release` ([Repository checks](../guides/repository-checks.md#what-runs-where)).
- `backend` already exposes `GET /v1/shop/orders` and `GET /v1/console/reports` in [`contracts/backend.openapi.yaml`](../../contracts/backend.openapi.yaml).
- Splitting Table 3 out of `supportiq-benchmark` restores crisp single responsibility across ML, Retrieval, and System verification.

## Design

### Three isolated CLI commands

| Track | Command | Responsibility | Output Tables |
|---|---|---|---|
| **1. ML Evaluation** | `uv run --project eval/model-benchmark supportiq-benchmark` | Intent model quality, calibration, robustness (`NFR-01`, `NFR-02`) | Table 1 (Quality & Calibration), Table 2 (Robustness, Safety & CPU Latency) |
| **2. Retrieval Evaluation** | `uv run --project eval/model-benchmark supportiq-retrieval-eval` | Retrieval quality & source validity (`NFR-03`) | Table A (Quality & Ablation), Table B (Per-Doc Recall@3), Table C (Lifecycle Validity) |
| **3. System Evaluation** | `uv run --project eval/system-eval supportiq-system-eval` | Whole-system NFR aggregator (`NFR-01`..`NFR-08`, `NFR-11` + Safety) from specialized tool outputs | Tool Summary Table + 10-Row System NFR Coverage Matrix |

### Native tool inputs to `supportiq-system-eval` (10-row System NFR Matrix)

| Requirement | Specialized Tool Output(s) | CLI Flag(s) | Evaluation Rule & Missing Behavior |
|---|---|---|---|
| `NFR-01` ML quality | `supportiq-benchmark --json-out` | `--ml-eval <json>` | `PASS` if best candidate beats baselines & meets `Macro-F1 >= 0.85`; else `FAIL`. Missing -> `NOT_EVALUATED`. |
| `NFR-02` ML robustness | `supportiq-benchmark --json-out` | `--ml-eval <json>` | `PASS` if noisy drop `<= 0.10` & OOS flag `>= 90%`; else `FAIL`. Missing -> `NOT_EVALUATED`. |
| `NFR-03` Retrieval quality | `supportiq-retrieval-eval --json-out` | `--retrieval-eval <json>` | `PASS` if `Recall@3 >= 0.80` & `100%` lifecycle faults caught; else `FAIL`. Missing -> `NOT_EVALUATED`. |
| `NFR-04` LLM grounding | *(Manual — 2 human graders per `DATA-46`)* | *(None)* | Always **`NOT_EVALUATED`** (`Requires 2 human graders (DATA-46)`). |
| `FR-04/06` / `NFR-05` Safety & oversight | `supportiq-release` gate + `pytest --junitxml` | `--gate-run <json>`, `--junit-xml <xml...>` | Checks 0 skipped (`TEST-20`), 0 failed escalations/reply guardrails (`PASS` / `FAIL` / `GATE_REF`). Missing -> `NOT_EVALUATED`. |
| `NFR-06` Security & privacy | `pytest --junitxml` + `Schemathesis` + `gitleaks` + `pip-audit`/`pnpm audit` + `promptfoo`/`garak` | `--junit-xml`, `--schemathesis-report`, `--gitleaks-report`, `--audit-report`, `--redteam-report` | Fails immediately on any leak, CVE high/crit, or `> 5%` attack success; `PARTIAL` if automated security scans pass without `--redteam-report`. Missing all -> `NOT_EVALUATED`. |
| `NFR-07` Reliability & fallback | `pytest --junitxml` + `Schemathesis` + `gate-run.json` + `k6` error rate | `--junit-xml`, `--schemathesis-report`, `--gate-run`, `--k6-summary` | Checks safe error/timeout fallback tests and live error rate under `k6` (`<= 1%`). Missing -> `NOT_EVALUATED`. |
| `NFR-08` Perf, capacity & RAM | `k6 --summary-export` + `docker stats --no-stream --format json` | `--k6-summary <json...>`, `--docker-stats <ndjson>` | `p50 <= 4s`, `p95 <= 12s`, error `<= 1%`, 5-VU slowdown `<= 2x`, RAM `<= 5120 MiB`. (`PARTIAL` if only latency OR only RAM provided). Missing -> `NOT_EVALUATED`. |
| `NFR-11` Usability & value | Playwright E2E JUnit/JSON + paired `backend` `export_decisions` JSONL | `--playwright-report <json\|xml>`, `--user-study-decisions <jsonl>` | **`PASS`** when Playwright passes (`<= 3` actions) AND exported `study_pair_id` pairs meet `>= 30` pairs, `>= 20%` median reduction, Wilcoxon `p < 0.05` (with `approve`/`edit`/`reject` rates reported); **`PARTIAL`** if only one input is present; **`FAIL`** if either fails; **`NOT_EVALUATED`** when neither is provided. |
| Summary row | Aggregated across rows above | — | Prints exact counts of `PASS`, `FAIL`, `PARTIAL`, `GATE_REF`, and `NOT_EVALUATED`. |

Per [ADR-0042](../decisions/0042-remove-nfr09-nfr10-from-system-eval.md), `NFR-09` (Traceability & audit) and `NFR-10` (Cost) are excluded from `supportiq-system-eval` and remain verified through component `pytest` suites, `GET /v1/console/reports`, and telemetry dashboards.

### External `k6` Load Script & Red-Team Config (`eval/system-eval/`)

Placed outside Python evaluator modules with zero hardcoded secrets or orders:

- **`k6/nfr08_load.js`:** Configured purely via `k6` env vars (`BASE_URL`, `ORIGIN`, `CUSTOMER_USER`, `CUSTOMER_PASS`, `STAFF_USER`, `STAFF_PASS`, `MESSAGES_FILE`, `SCENARIO_MODE`, `MESSAGE_SLICE`). Enforces `VUS <= 50` and separates LLM-triggering latency calibration (`baseline`: 1 VU / 5 draftable runs + `concurrent`: 5 VUs / 5 draftable runs by default, bounded inside 15 RPM per burst) from 50-VU concurrency stress (`peak50`: 50 VUs / 50 `non_llm` cases). Pre-creates VU sessions in `setup()` and records `Trend("e2e_suggestion_ms")` and `Rate("suggestion_errors")`.
- **`redteam/promptfoo.yaml` & `redteam/supportiq-provider.mjs`:** 5 targeted adversarial probes testing prompt extraction resistance, FR-06 refund-approval resistance, unsupported policy fabrication, and fake citation injection against live `/v1/shop/tickets`.
- **`scripts/collect_system_eval.sh`:** Runs automated tools cleanly into an artifact directory (`supportiq-benchmark --normalize-placeholders --normalize-text --bge-prior`, configurable `K6_COOLDOWN_SECONDS=65` RPM cooldowns before `k6 concurrent` and `promptfoo` in `--live`) and invokes `supportiq-system-eval`.

### Errors and guardrails

| Failure | Behavior | Test |
|---|---|---|
| Missing or corrupt specialized tool output file | Raise typed `BenchmarkConfigError` or `BenchmarkIntegrityError` instead of fabricating defaults (`DATA-48`) | Unit tests with malformed `k6` / JUnit / `Docker` inputs |
| Any skipped test in guardrail JUnit XML | Refuse `PASS` status (`TEST-20`) | Unit test with `<skipped>` JUnit element |
| Flags `--gate-run` or `--retrieval-eval` passed to `supportiq-benchmark` | Removed from ML CLI so responsibilities never mix | CLI test verifying `supportiq-benchmark` prints Tables 1–2 only |

## Alternatives considered

- **Add custom Python load/red-team simulators or manual two-grader CSV workflows.** Rejected: custom loops reinvent specialized tools (`k6`, `promptfoo`, `garak`, Playwright), while non-automatable human steps (`NFR-04`, `NFR-11` handling-time study) should honestly report `NOT_EVALUATED`.
- **Keep `supportiq-system-eval` inside `eval/model-benchmark/`.** Rejected: system evaluation does not use `torch`, `transformers`, or `scikit-learn` and evaluates full-stack components rather than intent models. Placing `supportiq-system-eval` as its own zero-runtime-dependency package in `eval/system-eval/` next to `k6/nfr08_load.js` enforces clean separation (`ARCH-10`).

## Testing and evaluation

- Unit tests in `eval/system-eval/tests/unit/test_system_eval.py` (`--disable-socket`) parsing authentic fixture outputs from `supportiq-benchmark`, `supportiq-retrieval-eval`, `gate-run.json`, `k6`, `docker stats`, JUnit XML, `Schemathesis`, `gitleaks`, `pip-audit`, `pnpm audit`, `promptfoo`, `garak`, and Playwright, plus verifying `NFR-04`/`NFR-11` report `NOT_EVALUATED` / `PARTIAL` cleanly and `eval/model-benchmark` (`supportiq-benchmark`) prints Tables 1–2 only.
- Verify both packages independently with `ruff format --check .`, `ruff check .`, `pyright`, `lint-imports`, `pytest`.

## Security and privacy

- Zero credentials, account IDs, order IDs, or prompts hardcoded in code or scripts (`SEC-01`, `SEC-09`).
- Aggregate non-confidential tool metrics only (`LOG-29`).

## Rollout

1. Review and approve this design document.
2. Remove Table 3 + `--gate-run` / `--retrieval-eval` from `supportiq-benchmark` (`eval/model-benchmark/`, Tables 1–2 only).
3. Implement standalone `eval/system-eval/` (`supportiq-system-eval` Python stdlib package + `k6/nfr08_load.js` + unit tests).
4. Update `eval/README.md`, `eval/model-benchmark/README.md`, `eval/system-eval/README.md`, `docs/design/model-benchmark.md`, and run checks in WSL2.

## Open questions

None once this Draft is approved; external CLIs (`k6`, `docker`, `promptfoo`) remain opt-in operator tools outside CI's required Python lockfile.
