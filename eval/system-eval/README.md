# Standalone Whole-System NFR Evaluation (`supportiq-system-eval`)

`eval/system-eval/` runs `supportiq-system-eval`, a zero-runtime-dependency Python stdlib package that aggregates authentic reports emitted by specialized external tools (`supportiq-benchmark`, `supportiq-retrieval-eval`, `k6`, `docker stats`, `pytest --junitxml`, `Schemathesis`, `gitleaks`, `pip-audit`, `pnpm audit`, `promptfoo`, `garak`, `Playwright`, and `supportiq-release` `gate-run.json`) into the 10-row System NFR Coverage Matrix ([design doc](../../docs/design/three-tier-nfr-evaluation.md), [ADR-0042](../../docs/decisions/0042-remove-nfr09-nfr10-from-system-eval.md)).

## Setup (WSL2 / Linux)

```bash
uv lock --project eval/system-eval
uv sync --project eval/system-eval
```

## Run system evaluation (`supportiq-system-eval`)

Any manual human check (`NFR-04` 2-grader groundedness and `NFR-11` `>= 30` ticket study until `--user-study-decisions` is supplied) or unprovided tool check displays **`NOT_EVALUATED`** with zero hardcoded defaults:

```bash
uv run --project eval/system-eval supportiq-system-eval \
  --ml-eval /tmp/ml-eval.json \
  --retrieval-eval /tmp/retrieval-nfr03.json \
  --gate-run eval/releases/release-2026-12-01-01/gate-run.json \
  --k6-summary /tmp/k6-baseline.json \
  --k6-summary /tmp/k6-concurrent.json \
  --docker-stats /tmp/docker-stats.ndjson \
  --junit-xml /tmp/backend-pytest.xml \
  --junit-xml /tmp/ai-service-pytest.xml \
  --schemathesis-report /tmp/schemathesis.xml \
  --gitleaks-report /tmp/gitleaks.json \
  --audit-report /tmp/pip-audit.json \
  --audit-report /tmp/pnpm-audit.json \
  --playwright-report /tmp/playwright.json \
  --user-study-decisions exports/decisions.jsonl \
  --json-out /tmp/system-eval.json
```

Supported specialized-tool inputs:

- `--ml-eval <json>`: `supportiq-benchmark --json-out` (`NFR-01`, `NFR-02`).
- `--retrieval-eval <json>`: `supportiq-retrieval-eval --json-out` (`NFR-03`).
- `--gate-run <json>`: `supportiq-release` `gate-run.json` (`GATE_REF` evidence for `NFR-05`, `NFR-07`).
- `--k6-summary <json>`: Repeatable `k6 --summary-export` output from `k6/nfr08_load.js` (`NFR-08`).
- `--docker-stats <ndjson>`: `docker stats --no-stream --format json` snapshot (`NFR-08` RAM).
- `--junit-xml <xml>`: Repeatable `pytest --junitxml` XML reports (`NFR-05`, `NFR-06`, `NFR-07`; fails on any skipped test per TEST-20).
- `--schemathesis-report <xml|json>`: Schemathesis JUnit XML or JSON report (`NFR-06`, `NFR-07`).
- `--gitleaks-report <json>`: `gitleaks --report-format json` array (`NFR-06`).
- `--audit-report <json>`: Repeatable `pip-audit --format json` or `pnpm audit --json` report (`NFR-06`).
- `--redteam-report <json|jsonl>`: Repeatable `promptfoo` JSON or `garak` `.report.jsonl` report (`NFR-06`; omitting keeps `NFR-06` `PARTIAL`).
- `--playwright-report <json|xml>`: Playwright JSON/JUnit E2E report (`NFR-11` UI action count; keeps `NFR-11` `PARTIAL` until `--user-study-decisions` is provided).
- `--user-study-decisions <jsonl>`: `backend` `export_decisions` JSONL with `study_pair_id` pairs (`NFR-11` `>=30` pairs, `>=20%` median time reduction, Wilcoxon signed-rank `p < 0.05`, and `approve`/`edit`/`reject` rates).
- `--json-out <path>`: Write machine-readable Tool Summary and 10-row NFR Matrix to JSON.
- `--strict`: Exit with code `1` if any System NFR row fails.

## `k6/nfr08_load.js` (`NFR-08` max 50 VUs)

Measures true NFR-08 latency (from `POST /v1/shop/tickets` until the draft part in `GET /v1/console/tickets/{id}` leaves `pending`) with zero hardcoded credentials, orders, or prompts, enforcing `VUS <= 50`:

- `SCENARIO_MODE=baseline`: `1 VU`, `5` `draftable` iterations (~5 requests / ~10 LLM calls incl. Writer + Judge).
- `SCENARIO_MODE=concurrent`: `5 VUs`, `5` `draftable` iterations (`K6_CONCURRENT_ITERS`, default `5` after `K6_COOLDOWN_SECONDS=65` RPM window reset per ADR-0043).
- `SCENARIO_MODE=peak50`: `50 VUs`, `50` `non_llm` (`human_agent` / `must_not_draft`) iterations (max 50-VU auth, DB, PII, DistilBERT + BGE concurrency without blowing LLM quota).

```bash
MESSAGES_FILE="$(pwd)/data/benchmarks/intent/v2/cases.jsonl"

SCENARIO_MODE=baseline k6 run \
  -e BASE_URL=http://127.0.0.1:8000 \
  -e ORIGIN=http://127.0.0.1:5173 \
  -e CUSTOMER_USER=customer-1 -e CUSTOMER_PASS="$CUSTOMER_PASS" \
  -e STAFF_USER=staff-1 -e STAFF_PASS="$STAFF_PASS" \
  -e MESSAGES_FILE="$MESSAGES_FILE" \
  --summary-export /tmp/k6-baseline.json \
  eval/system-eval/k6/nfr08_load.js

SCENARIO_MODE=concurrent k6 run \
  -e BASE_URL=http://127.0.0.1:8000 \
  -e ORIGIN=http://127.0.0.1:5173 \
  -e CUSTOMER_USER=customer-1 -e CUSTOMER_PASS="$CUSTOMER_PASS" \
  -e STAFF_USER=staff-1 -e STAFF_PASS="$STAFF_PASS" \
  -e MESSAGES_FILE="$MESSAGES_FILE" \
  --summary-export /tmp/k6-concurrent.json \
  eval/system-eval/k6/nfr08_load.js

SCENARIO_MODE=peak50 k6 run \
  -e BASE_URL=http://127.0.0.1:8000 \
  -e ORIGIN=http://127.0.0.1:5173 \
  -e CUSTOMER_USER=customer-1 -e CUSTOMER_PASS="$CUSTOMER_PASS" \
  -e STAFF_USER=staff-1 -e STAFF_PASS="$STAFF_PASS" \
  -e MESSAGES_FILE="$MESSAGES_FILE" \
  --summary-export /tmp/k6-peak50.json \
  eval/system-eval/k6/nfr08_load.js

docker stats --no-stream --format json > /tmp/docker-stats.ndjson
```

## Automated Specialized-Tool Collector (`scripts/collect_system_eval.sh`)

Collects all automated tool reports and feeds `supportiq-system-eval` in one pass:

```bash
# Offline tools only (pytest, pip-audit, pnpm audit, gitleaks, Playwright) + existing ML/Retrieval JSONs:
bash eval/system-eval/scripts/collect_system_eval.sh \
  --ml-json /tmp/ml-eval.json \
  --retrieval-json /tmp/retrieval-nfr03.json

# Full run including live local stack (start stack first via deploy/local/local-run.sh start):
bash eval/system-eval/scripts/collect_system_eval.sh \
  --ml-json /tmp/ml-eval.json \
  --retrieval-json /tmp/retrieval-nfr03.json \
  --live --with-redteam

# Re-aggregate reports already written in /tmp/supportiq-system-eval without re-running tests or LLM calls:
bash eval/system-eval/scripts/collect_system_eval.sh \
  --ml-json /tmp/ml-eval.json \
  --retrieval-json /tmp/retrieval-nfr03.json \
  --aggregate-only
```

> Before `--live`, export `CUSTOMER_PASS` and `STAFF_PASS` (and optionally `DATABASE_URL_OWNER` / `DATABASE_URL_APP` as shown in the [local run guide](../../docs/guides/local-run.md#run-the-backend-tests-against-the-local-database)). By default `collect_system_eval.sh` invokes `supportiq-benchmark` with `--normalize-placeholders --normalize-text --bge-prior` and paces live LLM stages via `K6_CONCURRENT_ITERS=5` + `K6_COOLDOWN_SECONDS=65` before `k6 concurrent` and before `promptfoo` (`baseline` `5` + `concurrent` `5` + `redteam/promptfoo.yaml` `5` = `15` real requests separated into independent 1-minute provider windows per ADR-0043). To keep memory and PostgreSQL connections stable alongside Docker, `collect_system_eval.sh` defaults all `pytest` steps (`ai-service` and `backend`) to `BACKEND_TEST_WORKERS=4` and `PLAYWRIGHT_WORKERS=2`.

## Checks

Run inside `eval/system-eval/`:

```bash
echo "[1/5] ruff format" && uv run ruff format --check . && \
echo "[2/5] ruff check" && uv run ruff check . && \
echo "[3/5] pyright" && uv run pyright && \
echo "[4/5] lint-imports" && uv run lint-imports && \
echo "[5/5] pytest" && uv run pytest
```
