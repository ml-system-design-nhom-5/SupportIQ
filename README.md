# SupportIQ

SupportIQ is an AI copilot that helps e-commerce customer support staff handle tickets faster and more consistently. The AI only suggests. Staff review every draft and decide what is sent.

> Course project for *Machine Learning in Production* (VNU-UET). Prototype with simulated data only.

## What it does

- Classifies each customer message into one of 46 intents with a self-trained ML model and shows a calibrated confidence.
- Retrieves versioned policy documents from a knowledge base (KB) and drafts a reply with citations.
- Lets staff edit, approve, reject, or escalate. Managers decide refunds, disputes, and policy exceptions. Nothing reaches a customer without a staff action.
- Replaces personal data with pseudonyms before any text leaves `backend`.
- Records staff decisions, source versions, and an insert-only audit log for evaluation, reports, and monitoring.

Full scope and requirements: [docs/product/requirements.md](docs/product/requirements.md).

## Architecture

Three components talk only through versioned contracts ([ADR-0001](docs/decisions/0001-system-architecture.md)). `backend` replicas keep no state between requests, and all shared state lives in PostgreSQL, on any hosting platform ([ADR-0011](docs/decisions/0011-deployment-and-runtime-topology.md)). The demo runs on free plans: `frontend` on Cloudflare Pages behind a same-origin proxy, `backend` on Render, and PostgreSQL on Supabase ([ADR-0016](docs/decisions/0016-hosting-on-free-tiers.md)).

```mermaid
flowchart LR
    Customer(["Customer"]) -->|"/shop"| FE["frontend"]
    Staff(["Staff and managers"]) -->|"/console"| FE
    Admin(["Admin"]) -->|"/admin"| FE
    FE -->|"backend contract"| BE["backend"]
    BE -->|"ai-service contract:<br/>pseudonymized text only"| AI["ai-service"]
    BE -->|"SQL"| DB[("PostgreSQL")]
    AI -->|"loads at startup"| ART[("Release manifest:<br/>model, KB, prompts, routing")]
    AI -->|"allow-listed host only"| LLM["LLM provider"]
    ML["ml/ & GitHub Releases"] -.->|"versioned model"| ART
```

| Component | Responsibility |
|---|---|
| `frontend` | Shop demo with a read-only catalog for simulated customers; review console for staff and managers; admin area for accounts and versions |
| `backend` | Ticket lifecycle, AI orchestration through a job queue, pseudonymization of personal data, permissions, the only path that sends replies, decision records and the audit log, reports, simulated commerce data |
| `ai-service` | Intent classification, retrieval, routing recommendation, drafts with citations, on pseudonymized text. Suggests only |

## Main flow

```mermaid
sequenceDiagram
    actor Customer
    actor Staff
    participant FE as frontend
    participant BE as backend
    participant AI as ai-service

    Customer->>FE: Submit a support request in /shop
    FE->>BE: Create ticket
    BE->>BE: Queue a suggestion job and pseudonymize the message
    par Analysis
        BE->>AI: Request analysis
        AI-->>BE: Intent distribution, documents, routing recommendation
    and Draft
        BE->>AI: Request draft
        AI-->>BE: Draft with citations, or abstain/escalate with reason codes
    end
    Staff->>FE: Review the ticket in /console
    Staff->>FE: Edit, approve, reject, or escalate
    FE->>BE: Record staff decision
    BE-->>Customer: Reply visible in /shop only after staff send it
    Note over BE,AI: If pseudonymization fails, or ai-service fails or times out, backend switches the ticket to manual handling and records the reason.
```

`backend` requests the analysis and the draft when a ticket is created ([contracts v1 design](docs/design/contracts-v1.md#suggestion-lifecycle)). Pipeline details: [ADR-0005](docs/decisions/0005-intent-independent-retrieval.md).

## Project status

The remaining historical data and documents of `main` are kept at their paths ([ADR-0028](docs/decisions/0028-repository-layout-for-the-pull-request-into-main.md), [ADR-0031](docs/decisions/0031-retiring-apps-and-the-evaluation-runners-of-main.md), [ADR-0037](docs/decisions/0037-deleting-pipeline-artifacts-and-root-tests.md)). Decisions are recorded in [docs/decisions/](docs/decisions/README.md), and contract changes in the [contracts changelog](contracts/CHANGELOG.md).

- `frontend`, `backend`, `ai-service`, `ml/`, `eval/`, `contracts/`, and `deploy/` exist, each with its README ([Repository layout](#repository-layout)).
- Two releases of `ai-service` are published, each after a passed run of the offline evaluation gate, with its gate run record and its manifest in [eval/releases/](eval/releases/). The first, `release-2026-11-18-02`, serves no KB document. Releases from `release-2026-11-23-01` onward serve the 14 policy documents of KB v2.1, so a request can get a draft: when the routing recommends one, or after staff choose the intent ([ai-service README, Known limits](ai-service/README.md#known-limits)).
- Each published release is one release archive on GitHub Releases, and [eval/releases/pinned-release.txt](eval/releases/pinned-release.txt) names the release in use (`release-2026-12-01-01`). The release command downloads and checks it for the Modal deploy and for the local run, and `ai-service/modal_app.py` deploys it on Modal ([ADR-0030](docs/decisions/0030-release-archives-and-the-modal-function-of-ai-service.md); [release command README, Release download](eval/release/README.md#release-download)). The demo deployment on Modal serves through the release process ([deploy README, Runs by hand](deploy/README.md#runs-by-hand)).
- The demo runs on the free plans of [ADR-0016](docs/decisions/0016-hosting-on-free-tiers.md) since 2026-11-26: `frontend` on Cloudflare Pages, `backend` on Render, PostgreSQL on Supabase, and `ai-service` on Modal. A merge into `main` migrates the database and deploys `backend` and `frontend`; `ai-service` is deployed by hand ([ADR-0035](docs/decisions/0035-automatic-deploy-after-a-merge-into-main.md)). Grafana Cloud is not set up yet ([deploy README](deploy/README.md)).
- Follow-ups are the [open issues labeled `tech-debt`](https://github.com/ml-system-design-nhom-5/SupportIQ/issues?q=is%3Aissue%20is%3Aopen%20label%3Atech-debt).

## Repository layout

| Path | Holds |
|---|---|
| `README.md` | This file |
| [`AGENTS.md`](AGENTS.md) | Instructions for AI coding agents |
| [`docs/`](docs/README.md) | Requirements, decisions, designs, rules, guides, templates, and the glossary |
| `.github/` | The CI workflows ([repository checks](docs/guides/repository-checks.md)) |
| [`contracts/`](contracts/README.md) | The API and data contracts between `frontend`, `backend`, and `ai-service`, with their examples, their changelog, and the tooling that checks them and serves them as mocks |
| [`frontend/`](frontend/README.md) | The web app: sign-in, the demo shop at `/shop`, the console at `/console`, and the admin area at `/admin`, with the Pages Function that is the ingress of the demo deployment |
| [`backend/`](backend/README.md) | Sign-in, the read-only shop, the ticket workflow behind `/console`, internal accounts, the simulated commerce data, the pseudonym maps, and the audit log |
| [`ai-service/`](ai-service/README.md) | The AI pipeline for `backend`: intent classification, retrieval of KB document versions, the routing recommendation, and LLM drafting with citations |
| [`ml/`](ml/README.md) | The run records of the intent model that `ai-service` serves, in `ml/runs/` |
| [`eval/`](eval/README.md) | The release command (`eval/release/`), gate run records and manifests (`eval/releases/`), KB ingestion outputs, ML/retrieval benchmarks ([`eval/model-benchmark/`](eval/model-benchmark/README.md)), and whole-system NFR aggregation ([`eval/system-eval/`](eval/system-eval/README.md)) |
| [`deploy/`](deploy/README.md) | The setup of the demo on free plans: the setup order, the settings of each platform, and the checks before and after the first deploy; and, in `deploy/local/`, the local run of the whole system ([local run guide](docs/guides/local-run.md)) |
| `data/` | Data committed unchanged: the KB versions in `data/raw/kb/<kb_version>/`, the interim escalation cases in `data/benchmarks/escalation/`, and the data of `main`: its other test and scenario sets in `data/benchmarks/`, and `data/business/`, `data/datasets/`, `data/intent/`, and `data/knowledge/`. Downloaded datasets, such as Bitext, are not committed ([DATA-06 to DATA-08](docs/rules/data-and-ml.md#data-layout)) |

Historical baseline runs of `main` are archived on GitHub Releases ([ADR-0037](docs/decisions/0037-deleting-pipeline-artifacts-and-root-tests.md)).

## Run and test on your machine

Follow these steps in order on a clean machine to install prerequisites, start the full SupportIQ system locally, try the main workflow, and reproduce the component and system-level evaluation suites. Detailed troubleshooting and reference options live in the [local run guide](docs/guides/local-run.md).

### 1. Install prerequisites

1. **Operating system and clone location:** Use Linux, macOS, or **Windows with WSL2** (enable Docker Desktop WSL integration for your distribution in **Settings → Resources → WSL integration**). On WSL2, clone the repository inside your Linux home directory (for example `~/SupportIQ`) rather than under `/mnt/<drive>/`. Keeping the clone in the Linux filesystem prevents slow Python virtualenv extraction across the Windows mount, line-ending mismatches in Prettier (`CRLF` vs `LF`), and Windows-vs-Linux path errors in Node tools ([local run guide, Requirements](docs/guides/local-run.md#requirements)). Run all commands below as your normal user, never as `root` or with `sudo`.
2. **Docker:** Install Docker Engine `>= 25` with Docker Compose `>= 2.20.2` (`docker compose`) and BuildKit (`docker buildx`). Give Docker Desktop or Colima at least **4 GiB of RAM** when running with AI (3 GiB is below the minimum).
3. **Python toolchain (`uv`):** Install [uv](https://docs.astral.sh/uv/) `0.11.11` or later (it installs and manages Python `3.14.4` pinned in [`.python-version`](.python-version)).
4. **Node.js and pnpm:** Install Node.js `24.22.2` ([`.nvmrc`](.nvmrc)) inside the same Linux/WSL2 shell (not a separate Windows install), then enable the pinned pnpm version (`12.16.1`):

   ```bash
   corepack enable pnpm
   ```

5. **Optional tools for full system evaluation:** Install [Grafana k6](https://grafana.com/docs/k6/latest/set-up/install-k6/) (on Ubuntu/WSL2, use the official `apt` repository instead of `snap` so `k6` can read files under your clone cleanly) for `NFR-08` load tests, and optionally `gitleaks` for secret scanning.

### 2. Start and configure the full local system

Run one command from the repository root. On the first start, `local-run.sh` asks for confirmation (`Proceed? [y/N]`), creates `.local-run/` with randomly generated database, service, and demo-account passwords, builds the container images, migrates PostgreSQL 17, and automatically seeds all simulated demo data and accounts (`backend seed --if-empty`).

#### Mode A — Full system with AI (recommended)

Requires a Gemini API key (free-tier AI Studio keys are allowed for local simulated testing only; never enter real personal data, per [local run guide, With AI](docs/guides/local-run.md#with-ai)). Export `GEMINI_API_KEY` in your shell or let the interactive prompt save it to `.local-run/gemini.env`, then run:

```bash
deploy/local/local-run.sh start
```

The first start downloads the pinned `ai-service` release named in [eval/releases/pinned-release.txt](eval/releases/pinned-release.txt) into `~/.cache/supportiq/releases/` and compiles the `ai-service` image (if Docker Desktop hits a bytecode-compile timeout at this step, allocate more CPUs/RAM in Docker Desktop Resources and run `start` again).

#### Mode B — Local system without AI (no API key, lower RAM)

```bash
deploy/local/local-run.sh start --without-ai
```

In this mode, `ai-service` does not start and every ticket enters manual handling.

#### Ports, status, and stop

- Web UI (`frontend`): <http://localhost:5173> (or <http://127.0.0.1:5173>)
- Backend API (`backend`): `http://127.0.0.1:8000`
- AI service (`ai-service`, Mode A only): `http://127.0.0.1:8001`
- PostgreSQL 17: `127.0.0.1:5434` (override with `LOCAL_DB_PORT=<port>` before `start`)

Useful lifecycle commands:

```bash
deploy/local/local-run.sh status
deploy/local/local-run.sh logs backend
deploy/local/local-run.sh stop
```

`stop` keeps the PostgreSQL volume so your local state remains intact across restarts. If you switched repository folders on the same machine and see `.local-run/secrets.env is missing, but the volume ... holds the database of an earlier start`, follow [local run guide, Remove the local data](docs/guides/local-run.md#remove-the-local-data) before starting fresh.

### 3. Try the demo workflow

The seed creates simulated accounts across all four roles ([backend README, Demo accounts](backend/README.md#demo-accounts)):

| Role | Demo login names | Password key in `.local-run/secrets.env` |
|---|---|---|
| `customer` | `customer-1`, `customer-2`, `customer-3` | `SEED_PASSWORD_CUSTOMER` |
| `staff` | `staff-1`, `staff-2` | `SEED_PASSWORD_STAFF` |
| `manager` | `manager-1`, `manager-2` | `SEED_PASSWORD_MANAGER` |
| `admin` | `admin-1`, `admin-2` | `SEED_PASSWORD_ADMIN` |

Print your generated demo passwords in your terminal (never commit or share `.local-run/secrets.env`):

```bash
grep '^SEED_PASSWORD_' .local-run/secrets.env
```

Try the end-to-end human-in-the-loop flow at <http://localhost:5173>:

1. Sign in as `customer-1`, open `/shop`, pick a simulated order, and submit a support request.
2. Sign out and sign in as `staff-1` at `/console` to inspect the predicted intent, confidence, retrieved KB citations, warnings, and AI draft (or abstain/escalation recommendation).
3. Edit, approve, reject, escalate, or submit a refund/dispute ticket for approval.
4. Sign in as `manager-1` to approve/send authority-required replies and view `/console/reports` (including latency and recorded LLM cost), or `admin-1` to manage accounts and view deployed asset versions at `/admin`.

### 4. Run component checks and tests standalone

To install JavaScript dependencies once for `contracts/` and `frontend/` (including Chromium for Playwright E2E tests):

```bash
pnpm --dir contracts install --frozen-lockfile
pnpm --dir frontend install --frozen-lockfile
pnpm --dir frontend exec playwright install chromium
```

Each component can then be verified independently ([repository checks](docs/guides/repository-checks.md)):

- **`contracts/`** ([Set up](contracts/README.md#set-up), [Commands](contracts/README.md#commands)): `pnpm --dir contracts run check` lints OpenAPI specs, custom rules, and examples; `pnpm --dir contracts run check:mock` verifies both Prism mocks.
- **`frontend/`** ([Set up](frontend/README.md#set-up), [Run](frontend/README.md#run), [Test](frontend/README.md#test)): `pnpm --dir frontend run check` checks formatting, lint, types, boundaries, and the generated API client; `pnpm --dir frontend test` runs unit tests, Storybook axe tests, and Playwright UI flows (`pnpm --dir frontend exec playwright test --workers=2` keeps memory bounded alongside Docker). `pnpm --dir frontend run dev:mock` serves the UI against the Prism mock at <http://localhost:5173>.
- **`backend/`** ([Set up](backend/README.md#set-up), [Run and test](backend/README.md#run-and-test)): `(cd backend && uv run pytest tests/unit)` runs without PostgreSQL. To run the full PostgreSQL integration and Schemathesis suites against the running local Compose database, follow [local run guide, Run the backend tests against the local database](docs/guides/local-run.md#run-the-backend-tests-against-the-local-database) (pass `-n 4` on high-core laptops to avoid saturating the single local Postgres container).
- **`ai-service/`** ([Set up](ai-service/README.md#set-up), [Run and test](ai-service/README.md#run-and-test)): `(cd ai-service && uv sync --locked --group deploy && uv run --locked --group deploy pytest)` runs fast offline tests without downloading PyTorch; add `--group torch` on Linux when running the PyTorch test group or serving locally.
- **`eval/release/`** ([Set up](eval/release/README.md#set-up), [Run and test](eval/release/README.md#run-and-test)): `uv run --project eval/release pytest eval/release` runs release-tool tests; the offline evaluation gate runs in Docker.

### 5. Reproduce ML, retrieval, and system NFR evaluations

SupportIQ separates model/retrieval evaluation ([`eval/model-benchmark/`](eval/model-benchmark/README.md)) from whole-system NFR aggregation ([`eval/system-eval/`](eval/system-eval/README.md)):

#### Step A — Run ML and retrieval benchmarks (`NFR-01`, `NFR-02`, `NFR-03`)

```bash
uv sync --locked --project eval/model-benchmark --group torch
uv run --project eval/model-benchmark --group torch supportiq-benchmark --json-out /tmp/ml-eval.json
uv run --project eval/model-benchmark --group torch supportiq-retrieval-eval --json-out /tmp/retrieval-nfr03.json
```

#### Step B — Run offline system evaluation (no live stack or LLM calls required)

Collects `ai-service` and `backend` unit tests, `pip-audit`, `pnpm audit`, `gitleaks`, Playwright UI action checks (`NFR-11`), and pinned gate evidence into `/tmp/supportiq-system-eval/system-eval.json` (pass `--ml-json` / `--retrieval-json` to reuse Step A outputs):

```bash
uv sync --locked --project eval/system-eval
bash eval/system-eval/scripts/collect_system_eval.sh \
  --ml-json /tmp/ml-eval.json \
  --retrieval-json /tmp/retrieval-nfr03.json
```

#### Step C — Run full live system evaluation (`NFR-06`, `NFR-08`, `NFR-10`, live Postgres tests)

1. Ensure the full stack with AI (`deploy/local/local-run.sh start`) and `k6` are running and available.
2. Export the generated demo passwords and local database URLs in your shell (do not commit `.local-run/secrets.env`):

   ```bash
   export CUSTOMER_PASS="$(sed -n 's/^SEED_PASSWORD_CUSTOMER=//p' .local-run/secrets.env)"
   export STAFF_PASS="$(sed -n 's/^SEED_PASSWORD_STAFF=//p' .local-run/secrets.env)"
   export MANAGER_PASS="$(sed -n 's/^SEED_PASSWORD_MANAGER=//p' .local-run/secrets.env)"
   export DATABASE_URL_OWNER="postgresql+asyncpg://supportiq_owner:$(sed -n 's/^LOCAL_DB_OWNER_PASSWORD=//p' .local-run/secrets.env)@127.0.0.1:$(cat .local-run/db-port)/supportiq"
   export DATABASE_URL_APP="postgresql+asyncpg://supportiq_app:$(sed -n 's/^LOCAL_DB_APP_PASSWORD=//p' .local-run/secrets.env)@127.0.0.1:$(cat .local-run/db-port)/supportiq"
   ```

3. Run the automated collector in live mode (`BACKEND_TEST_WORKERS=4` and `PLAYWRIGHT_WORKERS=2` are applied by default to keep local CPU/RAM stable; override via environment variables if needed). With `--with-redteam`, total LLM-eligible traffic stays bounded to ~20 requests (`5` `k6 baseline` + `10` `k6 concurrent` + `5` `promptfoo` probes), while `k6 peak50` tests `50` concurrent VUs using `non_llm` cases plus `docker stats`:

   ```bash
   bash eval/system-eval/scripts/collect_system_eval.sh \
     --ml-json /tmp/ml-eval.json \
     --retrieval-json /tmp/retrieval-nfr03.json \
     --live --with-redteam
   ```

4. To recompute the NFR coverage table from already-collected reports in `/tmp/supportiq-system-eval` without repeating tests or calling the LLM again, pass `--aggregate-only`:

   ```bash
   bash eval/system-eval/scripts/collect_system_eval.sh \
     --ml-json /tmp/ml-eval.json \
     --retrieval-json /tmp/retrieval-nfr03.json \
     --aggregate-only
   ```

Manual evaluations that require human participants (`NFR-04` 2-grader groundedness rubric and the `>= 30`-request handling-time comparison in `NFR-11` via `--user-study-decisions`) remain `NOT_EVALUATED` or `PARTIAL` until operator-supplied records are provided ([`eval/system-eval/README.md`](eval/system-eval/README.md)).

## Documentation

Start with [docs/README.md](docs/README.md): where every document lives and how to write one.

| Need | Go to |
|---|---|
| The whole system on one page | [Overview](docs/overview.md) |
| What we build and why | [Requirements](docs/product/requirements.md) |
| Why we chose what we chose | [Architecture decisions](docs/decisions/README.md) |
| How we write code | [Engineering rules](docs/rules/README.md) |
| What a term means | [Glossary](docs/glossary.md) |
| API contracts and the mock | [contracts/README.md](contracts/README.md) |
| How to run the whole system on your machine | [Local run](docs/guides/local-run.md) |
| How to run the repository checks | [Repository checks and CI](docs/guides/repository-checks.md) |
| Instructions for AI coding agents | [AGENTS.md](AGENTS.md) |

## Non-negotiable rules

1. Staff approve every reply. The system never sends replies or performs transactions on its own.
2. Every draft cites verifiable sources: a document ID and version for policy, and an order field for facts about the order. Without enough evidence, the AI abstains.
3. Simulated data only. Personal data is pseudonymized before it leaves `backend`. No secrets in the repository.
4. Design before code. Contracts before implementation.

Details: [docs/rules/](docs/rules/README.md). Team roles and ownership: [ADR-0001](docs/decisions/0001-system-architecture.md#team-allocation).
