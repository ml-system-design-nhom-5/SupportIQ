# SupportIQ

SupportIQ is an AI copilot prototype (simulated data only, VNU-UET *Machine Learning in Production*) for e-commerce customer support: `backend` classifies and pseudonymizes customer messages, `ai-service` drafts grounded replies from KB policy documents, and staff review, edit, approve, or escalate every reply in `/console` before a customer sees it ([requirements](docs/product/requirements.md), [architecture overview](docs/overview.md)).

## Guardrails

- **Human approval only:** The AI only suggests. Nothing reaches a customer and no order or refund action runs without a staff or manager decision ([FR-04, FR-06](docs/product/requirements.md)).
- **Grounded or abstained:** Drafts cite KB document IDs/versions and allow-listed `OrderContext` facts; low-evidence or out-of-policy requests abstain or recommend escalation ([FR-03, FR-05](docs/product/requirements.md)).
- **Simulated data & pseudonymization:** `backend` pseudonymizes personal data before any call to `ai-service` and blocks egress on pseudonymization failure ([ADR-0010](docs/decisions/0010-pseudonymization-and-egress-control.md)).
- **Contract-first changes:** APIs and schemas change in [`contracts/`](contracts/README.md) before code ([ADR-0001](docs/decisions/0001-system-architecture.md)).

## Architecture

```mermaid
flowchart LR
    Customer(["Customer (/shop)"]) --> FE["frontend"]
    Staff(["Staff & Manager (/console)"]) --> FE
    Admin(["Admin (/admin)"]) --> FE
    FE -->|"backend contract"| BE["backend"]
    BE -->|"ai-service contract<br/>(pseudonymized text)"| AI["ai-service"]
    BE -->|"SQL"| DB[("PostgreSQL 17")]
    AI -->|"pinned manifest"| ART[("Release archive:<br/>model, KB, prompts, routing")]
    AI -->|"allow-listed host"| LLM["Gemini API"]
    ML["ml/ & GitHub Releases"] -.->|"versioned model"| ART
```

| Component | Role | Contract & runtime |
|---|---|---|
| [`frontend/`](frontend/README.md) | React web app: `/shop` (read-only catalog, orders, support requests, reply ratings), `/console` (review & reports), `/admin` | Consumes [`backend.openapi.yaml`](contracts/backend.openapi.yaml); Cloudflare Pages ingress |
| [`backend/`](backend/README.md) | Auth, read-only shop, simulated commerce data, ticket workflow, PostgreSQL job queue, pseudonymization, decision/audit logs, reports | Serves `backend.openapi.yaml`; calls [`ai-service.openapi.yaml`](contracts/ai-service.openapi.yaml) |
| [`ai-service/`](ai-service/README.md) | Stateless intent classification, KB retrieval, routing, and cited drafting on pseudonymized text | Serves `ai-service.openapi.yaml`; Modal serverless deploy |

## Run and test on your machine

### Prerequisites

- **OS:** Linux, macOS, or Windows with WSL2 (clone inside your WSL2 Linux home, e.g. `~/SupportIQ`, not `/mnt/<drive>/`, to avoid slow venv extraction, `CRLF`/`LF` Prettier diffs, and Node path errors; see [local run requirements](docs/guides/local-run.md#requirements)). Never run as `root` or with `sudo`.
- **Docker:** Engine `>= 25`, Compose `>= 2.20.2` (`docker compose`), BuildKit enabled, and `>= 4 GiB` RAM when running `ai-service` (3 GiB fails the minimum check).
- **Python & Node:** [uv](https://docs.astral.sh/uv/) `>= 0.11.11` (manages Python `3.14.4` in [`.python-version`](.python-version)), Node `24.22.2` ([`.nvmrc`](.nvmrc)), and `corepack enable pnpm` (`12.16.1`).
- **Optional (system eval):** [Grafana k6](https://grafana.com/docs/k6/latest/set-up/install-k6/) (`apt` package on Ubuntu/WSL2, not `snap`) for `NFR-08`, plus `gitleaks`.

### Start the local stack

`local-run.sh` creates `.local-run/` secrets, builds images, migrates PostgreSQL 17, downloads the pinned AI release when enabled, and seeds simulated demo data on first start:

```bash
# With AI (reads GEMINI_API_KEY and JUDGE_GEMINI_API_KEY env vars, or prompts once into .local-run/gemini.env)
deploy/local/local-run.sh start

# Without AI (no Gemini key, lower RAM; all tickets enter manual handling)
deploy/local/local-run.sh start --without-ai

# Lifecycle
deploy/local/local-run.sh status
deploy/local/local-run.sh logs backend
deploy/local/local-run.sh stop
```

- **Ports:** Web UI `http://localhost:5173` · Backend `http://127.0.0.1:8000` · AI service `http://127.0.0.1:8001` · PostgreSQL `127.0.0.1:5434` (`LOCAL_DB_PORT`).
- **Demo accounts:** `customer-1`..`customer-3`, `staff-1`..`staff-2`, `manager-1`..`manager-2`, `admin-1`..`admin-2`. Read generated passwords with `grep '^SEED_PASSWORD_' .local-run/secrets.env` (never commit `.local-run/secrets.env`).
- Full local workflow, resets, and troubleshooting: [local run guide](docs/guides/local-run.md).

### Component checks and tests

Install JavaScript dependencies once (`contracts/` and `frontend/`):

```bash
pnpm --dir contracts install --frozen-lockfile
pnpm --dir frontend install --frozen-lockfile
pnpm --dir frontend exec playwright install --with-deps chromium
```

| Area | Commands | Notes |
|---|---|---|
| `contracts/` | `pnpm --dir contracts run check && pnpm --dir contracts run check:mock` | Lints OpenAPI + examples; tests both Prism mocks |
| `frontend/` | `pnpm --dir frontend run check && pnpm --dir frontend test` | `dev:mock` serves UI against Prism on `:5173`; pass `--workers=2` to Playwright alongside Docker |
| `backend/` (unit) | `(cd backend && uv run pytest tests/unit)` | Needs no PostgreSQL |
| `backend/` (full) | See below (`DATABASE_URL_*` against running `supportiq-local`) | Pass `-n 4` on high-core machines to avoid saturating the single local DB |
| `ai-service/` | `(cd ai-service && uv sync --locked --group deploy && uv run --locked --group deploy pytest -n 4)` | Offline tests without PyTorch; add `--group torch` on Linux for PyTorch tests or serving |
| `eval/release/` | `uv run --project eval/release pytest -n 4 eval/release` | Offline evaluation gate runs in Docker |

Full `backend/` PostgreSQL + Schemathesis suite against the running `supportiq-local` database:

```bash
cd backend && \
DATABASE_URL_OWNER="postgresql+asyncpg://supportiq_owner:$(sed -n 's/^LOCAL_DB_OWNER_PASSWORD=//p' ../.local-run/secrets.env)@127.0.0.1:$(cat ../.local-run/db-port)/supportiq" \
DATABASE_URL_APP="postgresql+asyncpg://supportiq_app:$(sed -n 's/^LOCAL_DB_APP_PASSWORD=//p' ../.local-run/secrets.env)@127.0.0.1:$(cat ../.local-run/db-port)/supportiq" \
uv run --locked pytest -n 4
```

### Evaluations (`NFR-01` to `NFR-08`, `NFR-11`)

```bash
# 1. ML & retrieval benchmarks (NFR-01..03)
uv sync --locked --project eval/model-benchmark --group torch
uv run --project eval/model-benchmark --group torch supportiq-benchmark \
  --normalize-placeholders --normalize-text --bge-prior --json-out /tmp/ml-eval.json
uv run --project eval/model-benchmark --group torch supportiq-retrieval-eval --json-out /tmp/retrieval-nfr03.json

# 2. Offline system evaluation
uv sync --locked --project eval/system-eval
bash eval/system-eval/scripts/collect_system_eval.sh \
  --ml-json /tmp/ml-eval.json --retrieval-json /tmp/retrieval-nfr03.json

# 3. Live system evaluation (requires running AI stack + k6)
export CUSTOMER_PASS="$(sed -n 's/^SEED_PASSWORD_CUSTOMER=//p' .local-run/secrets.env)"
export STAFF_PASS="$(sed -n 's/^SEED_PASSWORD_STAFF=//p' .local-run/secrets.env)"
export DATABASE_URL_OWNER="postgresql+asyncpg://supportiq_owner:$(sed -n 's/^LOCAL_DB_OWNER_PASSWORD=//p' .local-run/secrets.env)@127.0.0.1:$(cat .local-run/db-port)/supportiq"
export DATABASE_URL_APP="postgresql+asyncpg://supportiq_app:$(sed -n 's/^LOCAL_DB_APP_PASSWORD=//p' .local-run/secrets.env)@127.0.0.1:$(cat .local-run/db-port)/supportiq"
bash eval/system-eval/scripts/collect_system_eval.sh \
  --ml-json /tmp/ml-eval.json --retrieval-json /tmp/retrieval-nfr03.json --live --with-redteam
```

Pass `--aggregate-only` to recompute `/tmp/supportiq-system-eval/system-eval.json` from existing reports. Operator-supplied human records remain required for `NFR-04` and `NFR-11` (`--user-study-decisions`, see [`eval/system-eval/README.md`](eval/system-eval/README.md)).

## Project status

- **Pinned AI release:** [`eval/releases/pinned-release.txt`](eval/releases/pinned-release.txt) (`release-2026-12-02-01`), distributed via GitHub Releases with KB v2.1 (`14` policy documents) and gate records in [`eval/releases/`](eval/releases/) ([ADR-0030](docs/decisions/0030-release-archives-and-the-modal-function-of-ai-service.md), [ai-service known limits](ai-service/README.md#known-limits)).
- **Code ahead of the gated release:** the intent calibration of [ADR-0043](docs/decisions/0043-judge-budget-live-cadence-and-training-free-intent.md) (Proposed) runs on every request of `ai-service`, but the offline evaluation gate of `release-2026-12-02-01` ran at commit `36c24167`, before that code existed ([gate run](eval/releases/release-2026-12-02-01/gate-run.json)). The project lead decided on 2026-12-10 to keep it on; a release whose gate measures it is open work.
- **Hosting:** Cloudflare Pages (`frontend`), Render (`backend`), Supabase (`PostgreSQL`), and Modal (`ai-service`, manual deploy), with automatic migrations and deploys for `backend` and `frontend` on merges to `main` ([ADR-0016](docs/decisions/0016-hosting-on-free-tiers.md), [ADR-0035](docs/decisions/0035-automatic-deploy-after-a-merge-into-main.md)). `backend` exports its traces, metrics, and logs to Grafana Cloud; the export of `ai-service` is pending ([`deploy/README.md`](deploy/README.md), Setup order, step 9.8). The next Modal deploy needs `JUDGE_GEMINI_API_KEY` in the Modal Secret ([ADR-0044](docs/decisions/0044-a-gemini-api-key-of-its-own-for-the-runtime-judge.md)).
- **History & follow-ups:** Baseline runs archived on GitHub Releases ([ADR-0037](docs/decisions/0037-deleting-pipeline-artifacts-and-root-tests.md)); decisions in [`docs/decisions/`](docs/decisions/README.md); contract changes in [`contracts/CHANGELOG.md`](contracts/CHANGELOG.md); open work labeled [`tech-debt`](https://github.com/ml-system-design-nhom-5/SupportIQ/issues?q=is%3Aissue%20is%3Aopen%20label%3Atech-debt).

## Repository layout

| Path | Holds |
|---|---|
| [`AGENTS.md`](AGENTS.md) | Instructions for AI coding agents |
| [`docs/`](docs/README.md) | Requirements, ADRs, design docs, rules, guides, glossary |
| `.github/` | CI workflows ([repository checks](docs/guides/repository-checks.md)) |
| [`contracts/`](contracts/README.md) | OpenAPI contracts, examples, changelog, and Prism mocks |
| [`frontend/`](frontend/README.md) | Web app (`/shop`, `/console`, `/admin`) and Cloudflare Pages ingress |
| [`backend/`](backend/README.md) | Auth, read-only shop, simulated commerce data, ticket workflow, pseudonymization, audit log |
| [`ai-service/`](ai-service/README.md) | Stateless ML intent, KB retrieval, routing, and cited drafting service |
| [`ml/`](ml/README.md) | Intent-model training run records (`ml/runs/`) |
| [`eval/`](eval/README.md) | Release gate CLI (`eval/release/`), manifests, ML/retrieval & system evals |
| [`deploy/`](deploy/README.md) | Production deploy setup and Docker Compose local runner (`deploy/local/`) |
| `data/` | Raw KB versions, escalation sets, and frozen benchmark/business data ([DATA-06..08](docs/rules/data-and-ml.md#data-layout)) |

## Documentation

| Need | Go to |
|---|---|
| Doc standards | [Documentation handbook](docs/README.md) |
| System overview | [Overview](docs/overview.md) |
| Scope & requirements | [Requirements](docs/product/requirements.md) |
| Decisions & rules | [ADRs](docs/decisions/README.md) · [Engineering rules](docs/rules/README.md) · [Glossary](docs/glossary.md) |
| Team roles & CI | [Team allocation](docs/decisions/0001-system-architecture.md#team-allocation) · [Repository checks and CI](docs/guides/repository-checks.md) |
