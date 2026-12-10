# Local run of the whole system

> **Status:** Active · **Owner:** project lead · **Last reviewed:** 2026-12-10

This guide starts the whole SupportIQ system on your machine with one command: PostgreSQL 17, `backend` with the simulated demo data, `frontend`, `ai-service` with the newest published release unless you turn the AI off, and optionally the local Grafana stack. It is for testers and developers of the team. The [local run design](../design/local-run.md) records why it works this way.

## Requirements

- Linux, macOS, or Windows with WSL2. On Windows, run `deploy/local/local-run.sh` inside WSL2, with the WSL integration of Docker Desktop turned on for your distribution (Settings, Resources, WSL integration).
- bash, and Docker Engine 25 or later (the Docker API 1.44 or later) with Compose 2.20.2 or later (`docker compose`, not `docker-compose`) and BuildKit (`docker buildx`). Docker Desktop and Colima both work. On Linux, install Docker as [the Docker documentation](https://docs.docker.com/engine/install/) shows: the `docker.io` package of a distribution can be older.
- A clone of this repository. Docker Desktop and Colima share only your home folder with their virtual machine by default, so keep the clone, a release folder, and the release cache under your home folder.
- Your normal user. The script refuses to run as root or with `sudo`.
- With AI: enough memory for Docker, which `start` checks before it changes anything, naming the minimum and the memory found, and two keys of the Gemini API, of the drafts and of the judge, which the first start asks for ([The Gemini keys](#the-gemini-keys)). The default virtual machine of Colima has 2 GiB. To give Docker more, run `colima stop`, then `colima start --memory 4`, or raise the memory of Docker Desktop in Settings, Resources. Docker reports less memory than its virtual machine has, so a machine of 3 GiB stays below the minimum.

`start` checks every requirement before it changes anything. When one is missing, it names it, prints the command that installs it, and stops. It installs nothing itself.

## Start

Run this in the repository root:

```bash
deploy/local/local-run.sh start
```

1. It checks the requirements, and that the ports 5173, 8000, 8001, and the port of PostgreSQL on `127.0.0.1` are free ([The PostgreSQL port](#the-postgresql-port)).
2. It picks the release of `ai-service`: the newest published one, which `eval/releases/pinned-release.txt` names, from the release cache ([Releases](#releases)). When a Gemini key is neither set nor saved, it asks for it ([The Gemini keys](#the-gemini-keys)).
3. When this start downloads or creates something, such as on the first start, it prints its plan and asks once: `Proceed? [y/N]`. Only `y` goes on, and `--yes` answers the question: `deploy/local/local-run.sh start --yes`. The plan names every action: creating `.local-run/` with random local passwords, saving the key, downloading the release with its size, building the images, creating the database with the demo data, the port of PostgreSQL, and the migrations.
4. It builds the images of `backend`, `frontend`, and `ai-service` from your working tree, one at a time, downloads the release when it is not in the cache, starts `ai-service` first, then the other parts, and waits until each one is healthy. It then prints what the setup did, such as `database.migrated` and `seed.loaded`, the URLs, the release folder, the demo accounts, and how to connect to PostgreSQL.

Open <http://localhost:5173> or <http://127.0.0.1:5173>. To start without AI, run `deploy/local/local-run.sh start --without-ai` ([Modes](#modes)).

The first start builds the images, downloads the release, and takes the longest. A later start that downloads and creates nothing asks no question: it prints one line, rebuilds the images from the cache, runs the pending migrations, and keeps the data of the database. A change of a file that an image installs its dependencies from, for example after a `git pull`, makes the rebuild download every package of that image again, so `start` counts it as a download: the plan names the image and the file, and asks the question. These files are the `Dockerfile`, `pyproject.toml`, and `uv.lock` of `backend/` and of `ai-service/`, and `deploy/local/frontend.Dockerfile` with `package.json`, `pnpm-lock.yaml`, and `pnpm-workspace.yaml` of `frontend/`; `start` records their SHA-256 in `.local-run/image-inputs/` after each build. The Dockerfiles copy `README.md` after the dependencies, so a change of a README rebuilds without a download; before 2026-11-28 it did not, and a change of `ai-service/README.md` made the next start with AI take 1386 s. When the local run already runs in the same mode, `start` prints the URL and changes nothing: the parts keep the code of their last start. To run the changes of your working tree, run `stop`, then `start`.

Ctrl+C during `start` stops the parts that this start launched, keeps the data, and ends with status 130.

## Demo accounts

The demo data is the simulated seed of `backend` ([backend README, Demo accounts](../../backend/README.md#demo-accounts)).

| Login name | Role | Password |
|---|---|---|
| `customer-1`, `customer-2`, `customer-3` | `customer` | `SEED_PASSWORD_CUSTOMER` |
| `staff-1`, `staff-2` | `staff` | `SEED_PASSWORD_STAFF` |
| `manager-1`, `manager-2` | `manager` | `SEED_PASSWORD_MANAGER` |
| `admin-1`, `admin-2` | `admin` | `SEED_PASSWORD_ADMIN` |

The first start generates each password into `.local-run/secrets.env`, which git ignores and only you can read. `start` never prints a password, and a `SEED_PASSWORD_*` of your shell does not replace one. To read the four, run:

```bash
grep '^SEED_PASSWORD_' .local-run/secrets.env
```

## The PostgreSQL port

PostgreSQL listens on `127.0.0.1:5434` by default, so a PostgreSQL of your own on 5432, or the cluster of the backend README on 5433, keeps its port. To use another port, set `LOCAL_DB_PORT` before `start`:

```bash
LOCAL_DB_PORT=5440 deploy/local/local-run.sh start
```

- `start` stops when the value is not a port number from 1 to 65535, or when the port is taken. It never picks another port by itself.
- The start that creates the database records its port in `.local-run/db-port`. A later start with another port warns that every tool connected to the old port, such as `psql` or a test run, must change, and asks the question again.
- The last message of `start` gives the connection: host `127.0.0.1`, the port, the database `supportiq`, and the user `supportiq_owner`, whose password is `LOCAL_DB_OWNER_PASSWORD` in `.local-run/secrets.env`.

## Modes

### With AI

This is the default. `ai-service` runs with one release folder and two Gemini keys ([The Gemini keys](#the-gemini-keys)), and needs the port 8001. The image installs torch, so it runs on Apple silicon and on Intel machines alike.

- A key of the free plan of the Gemini API is allowed only for this local run ([SEC-07](../rules/security-and-privacy.md#data-sent-to-llm-providers)). Under the section Unpaid Services of the [Gemini API Additional Terms of Service](https://aistudio.google.com/docs/terms#unpaid-services) (effective 2026-03-23, read on 2026-11-23), Google uses what you send to "provide, improve, and develop Google products and services and machine learning technologies", "human reviewers may read, annotate, and process your API input and output", and the terms say: "Do not submit sensitive, confidential, or personal information to the Unpaid Services." So never type real data into the local run: use only the simulated demo data, and assume that Google can read every request.

- `ai-service` checks every file of the release folder against its manifest and stops when one differs or when the folder holds another file, such as a `.DS_Store` of macOS. `start` then stops before `backend` starts.
- With the first release, `release-2026-11-18-02`, no request gets a draft, so a wrong key gives no sign. With the release in use, `release-2026-11-23-01`, a request can get a draft, when the routing recommends one or after staff choose the intent, and a draft step with a wrong key ends `llm_unavailable`, and staff handle the ticket manually ([ai-service README, Known limits](../../ai-service/README.md#known-limits)).
- The deferred judgment of [ADR-0045](../decisions/0045-deferred-runtime-judge.md) is on in the local run, as step 5 of the [deferred runtime judge design, Rollout](../design/deferred-runtime-judge.md#rollout) plans. A draft whose judge cannot finish within the LLM budget reaches staff with the tag "AI judge is checking this draft", and `backend` gets the verdict later. To turn it off, start with `JUDGE_DEFERRAL_ENABLED=false deploy/local/local-run.sh start`. `ai-service` itself keeps `false` as the default of the setting. The judge usually finishes in time, so a draft rarely shows the tag. To see it on every first draft, start with `JUDGE_ATTEMPT_TIMEOUT_MS=10000 JUDGE_DEFERRED_TIMEOUT_MS=10000 deploy/local/local-run.sh start`: the judge never has a whole attempt of the 10 s budget left, so it is always deferred, and the deferred judgment has 10 s.
- On a virtual machine with 2 CPUs and 4 GiB, the first analysis after a start took 6.4 s in one test run and 6.8 s in another, and the later ones under 1 s. `backend` waits 3 s for an analysis, so the first suggestion can show its analysis as unavailable. Staff can run the AI again on that ticket with Try AI again in the console.

### Without AI

```bash
deploy/local/local-run.sh start --without-ai
```

No `ai-service` runs, so every suggestion part ends unavailable and staff handle each ticket manually. It needs no release, no price file, and no key. An empty answer to the key prompt also runs that one start without AI.

### With the local Grafana stack

```bash
deploy/local/local-run.sh start --observability
```

- It adds one `grafana/otel-lgtm` container ([ADR-0007](../decisions/0007-observability-stack.md), statement 4), and sets `TELEMETRY_EXPORTER=otlp_local` and `OTLP_ENDPOINT=http://otel-lgtm:4318` for `backend` and `ai-service`, which send their traces, metrics, and logs to it over plain HTTP inside the Compose network ([telemetry design, Settings of `backend`](../design/telemetry-export-and-dashboards.md#settings-of-backend)). `ai-service` exports them once it implements [ADR-0039](../decisions/0039-telemetry-export-from-ai-service.md), phase B of the design; until then it ignores both settings. Without `--observability`, neither setting is set, so nothing is exported.
- Open <http://localhost:3000>: the home dashboard is System overview, and the folder SupportIQ holds the six dashboards ([The dashboards](#the-dashboards)). With dev mode on, the console and the admin area link to them ([The links of dev mode](#the-links-of-dev-mode)).
- It also needs the port 3000. On a virtual machine with 2 CPUs and 4 GiB, together with `ai-service`, `otel-lgtm` was healthy after 281 to 408 s in three test runs, and `start` waits for it. The telemetry stays in the container and is gone after `stop`. Grafana sends no usage statistics and installs no plugin.
- Sign in to Grafana as the user `admin`, a Grafana account of its own, not the demo account `admin-1` of SupportIQ. Its password is `LOCAL_GRAFANA_ADMIN_PASSWORD` from your shell when you set it; otherwise `start` generates one into `.local-run/secrets.env`, where `grep '^LOCAL_GRAFANA_ADMIN_PASSWORD=' .local-run/secrets.env` shows it.
- Anonymous access is off. The image `grafana/otel-lgtm:0.41.0` would let any visitor in with the role Admin (its `docker/run-grafana.sh` sets `GF_AUTH_ANONYMOUS_ENABLED=true` by default), so `compose.yaml` sets `GF_AUTH_ANONYMOUS_ENABLED=false`. Grafana listens on `127.0.0.1` only.

The options combine: `start --observability` runs the AI and the Grafana stack, and `start --without-ai --observability` runs the Grafana stack alone. To change the mode, run `stop` first.

Together, the AI and the Grafana stack need more of the machine. In test runs with both, on a virtual machine of Docker with 2 CPUs and 4 GiB:

- `ai-service` was healthy after 259 to 419 s, and `otel-lgtm` after 281 to 408 s, in three runs;
- each analysis then took about 94 s, much longer than `backend` waits, so every ticket went to manual handling (`ai_service_unavailable`);
- the health check of `ai-service` took longer than its 5 s, so Compose marked it unhealthy.

So `start` prints a warning when Docker has 2 CPUs or fewer with both, and goes on. With the AI alone on the same machine, the analyses took 6.4 s, then 0.26 s. Give the virtual machine more CPUs and memory (Docker Desktop: Settings, Resources; Colima: `colima stop`, then `colima start --cpu <count> --memory <GiB>`), or start one option at a time.

## The dashboards

With `--observability`, the local Grafana loads the six dashboards of the [telemetry design, Dashboards](../design/telemetry-export-and-dashboards.md#dashboards), the four of [LOG-27](../rules/logging-and-observability.md#dashboards) and one per component, from the files in [`deploy/observability/dashboards/`](../../deploy/observability/dashboards/):

| Dashboard | File | Shows |
|---|---|---|
| System overview, the home dashboard | `system-overview.json` | One tile per other dashboard; the end-to-end p50 and p95 against NFR-08; the `5xx` share of `backend`; the AI error rate; the LLM cost per suggestion; the readiness of `backend` and `ai-service`, and `frontend` as not measured |
| AI pipeline | `ai-pipeline.json` | The latency per step; the outcomes by draft status and the AI reason codes; the abstention and escalation rates; the LLM tokens and cost; the pseudonymization failures, the masks applied, and the job lease expirations |
| Staff outcomes | `staff-outcomes.json` | The decisions, and the approve, edit, reject, and escalate rates by intent; the staff reason codes by decision; the handling time p50, assisted against manual |
| Ticket trace | `ticket-trace.json` | The traces of a ticket ID, the trace of a trace ID, and its log lines |
| Backend | `backend.json` | Requests per second, `5xx` share, and p50 and p95 latency by route; log lines per level; the newest `warning` and `error` lines with their trace IDs |
| ai-service | `ai-service.json` | The step latency and the failed calls that `backend` measures; the panels of Backend for `ai-service`, plus p50 and p95 per pipeline step |

- `compose.yaml` mounts the folder and the provisioning file [`deploy/observability/provisioning/dashboards.yaml`](../../deploy/observability/provisioning/dashboards.yaml) read-only into `otel-lgtm`. Grafana puts the dashboards in the folder SupportIQ and reads the folder again every 30 s, so a changed file shows without a restart. `deploy/local/tests/smoke-check.sh observability` checks that Grafana has the six dashboards in that folder, and System overview as its home dashboard. Grafana 13 loads the home file as a dashboard of its own, so the home page opens System overview under the UID `default-home-dashboard`; the links and the folder use `supportiq-system-overview`.
- Grafana saves no change over these dashboards and deletes none of them, because the files in git are the source ([LOG-26](../rules/logging-and-observability.md#dashboards)). To change a dashboard, edit its file, or change it in Grafana, export its JSON, and replace the file. pre-commit then runs `deploy/observability/check_dashboards.py` on it: the fixed UID, the tag `supportiq` with the links bar, a unit on every panel that shows values ([LOG-28](../rules/logging-and-observability.md#dashboards)), and data sources only through the variables Metrics, Logs, and Traces.
- The description of each panel names its source metric. Stats, gauges, and bars count over the time range of the dashboard, and time series per interval. A count over the range adds the last value of each series that appeared inside the range: a counter series appears with its first event, so `increase()` alone would miss that event. A panel turns red only at a threshold of the [telemetry design, Thresholds on panels](../design/telemetry-export-and-dashboards.md#thresholds-on-panels), and its description names the owner and the first action; nobody is paged ([LOG-32](../rules/logging-and-observability.md#alerts-and-retention)).
- Before phase B, the panels of the ai-service dashboard under "Measured by ai-service", and the step latency inside `ai-service` on AI pipeline, stay empty and say why.
- The label selectors of each service live in the hidden constants `*_selector` of each dashboard, the one place to change when a store names a label otherwise.

### The links of dev mode

With `--observability`, `start` gives `frontend` three settings, so dev mode links to the local Grafana ([telemetry design, Grafana links in dev mode](../design/telemetry-export-and-dashboards.md#grafana-links-in-dev-mode)). The dev server reads them when it starts:

| Setting | Value | Where the link shows |
|---|---|---|
| `VITE_GRAFANA_TRACE_URL` | `http://127.0.0.1:3000/d/supportiq-ticket-trace/ticket-trace?var-trace_id={trace_id}` | The trace ID in the developer details, which opens Ticket trace with that trace |
| `VITE_GRAFANA_SYSTEM_OVERVIEW_URL` | `http://127.0.0.1:3000/d/supportiq-system-overview/system-overview` | The developer details of the admin area |
| `VITE_GRAFANA_AI_PIPELINE_URL` | `http://127.0.0.1:3000/d/supportiq-ai-pipeline/ai-pipeline` | The developer details of the admin area |

The port is `LOCAL_GRAFANA_PORT` of `deploy/local/local-run.env`. Without `--observability`, the three settings stay unset and no link shows. A value of your shell never replaces them: `start` clears them first.

## Measurements of the telemetry

The measurements of the [telemetry design, Testing and evaluation](../design/telemetry-export-and-dashboards.md#testing-and-evaluation), in a local run with `--observability`, after `deploy/local/tests/smoke-check.sh observability` passed. No value is recorded before it is measured.

| Measurement | How | Date | Commit | Value |
|---|---|---|---|---|
| Active metric series in the local Prometheus, against the 10,000 of the Grafana Cloud free tier ([ADR-0016, Platforms](../decisions/0016-hosting-on-free-tiers.md#platforms)) | In Grafana, Explore, the data source of Metrics: `count({__name__=~".+"})`, after six tickets with AI: three replies without a draft, one escalation, one approved draft, and one reply proposal | 2026-12-03 | `4d17c50` | 790 in all, of which 272 with `job="backend"`. The other 518 come from `otel-lgtm` itself: its collector, and the metrics that its Tempo derives from spans. `backend` does not send them |
| Memory of `backend` with export on, `TELEMETRY_EXPORTER=otlp_local` | `docker stats --no-stream` for the container of `backend`, in a start with `--observability`, against the RAM part of NFR-08 | 2026-12-03 | `4d17c50` | 176.5 MiB after the smoke checks; 200.4 MiB and then 196.2 MiB after the six tickets. The whole stack used about 2.3 GiB, against the 5 GB of NFR-08 |
| Memory of `backend` with export off, `TELEMETRY_EXPORTER` unset (`none`) | The same, in a start without `--observability`, after the same steps | 2026-12-03 | `4d17c50` | 176.9 MiB and 177.3 MiB after the smoke checks, the same as with export on at that step |
| Panels with data | Each panel of the six dashboards shows data, or names why it cannot yet, such as the steps inside `ai-service` before phase B | 2026-12-03 | `4d17c50` | Every metric, label, log, and trace query returns data, except: the job lease expirations, the masks, the AI escalation rate, and the edit and reject rates are 0, because none happened; the handling time of `manual` tickets and its share are empty, because every ticket was `assisted`; the panels measured by `ai-service` are empty before phase B. A time series built on `rate()` needs traffic across several export intervals of 60 s, so a burst of a few minutes shows in the stats, not in the time series |

## The Gemini keys

`ai-service` needs two keys of the Gemini API: the key of the drafts, and the key of the runtime judge, which must differ ([ADR-0044](../decisions/0044-a-gemini-api-key-of-its-own-for-the-runtime-judge.md)). Gemini counts its rate limits per project, not per key, so create the key of the judge in another Google Cloud project; otherwise the judge shares the limit of the drafts. For each key, `start` takes the first one of these:

1. `GEMINI_API_KEY` or `JUDGE_GEMINI_API_KEY` of your shell. It goes only to `ai-service` and is never written to a file.
2. The key saved in `.local-run/gemini.env`, which git ignores and only you can read.
3. In a terminal, a prompt for each missing key, first the key of the drafts, then the key of the judge: `start` names the page where you create a free key, [the API keys page of Google AI Studio](https://aistudio.google.com/apikey), and reads the key without showing it. Press Enter alone to run this start without AI. The keys are saved in `.local-run/gemini.env` only after you answer `y` to the question; after `N`, nothing is saved.

Without a terminal, or with `--yes`, a start without both keys stops and says how to get the missing one: `--yes` never enters a key. An empty value, the placeholders `replace-with-a-gemini-api-key` and `replace-with-a-judge-gemini-api-key` of `ai-service/.env.example`, `YOUR_GEMINI_API_KEY`, and `YOUR_JUDGE_GEMINI_API_KEY` count as no key. A start stops, and saves nothing, when the two keys are equal.

- A `.local-run/gemini.env` saved before the key of the judge existed holds only the key of the drafts. The next start with AI asks for the key of the judge only, and saves it next to the saved key.
- To enter or replace the saved keys, run `deploy/local/local-run.sh set-key` in a terminal. It asks for both keys and saves them at once; an empty answer keeps the saved key. A running `ai-service` keeps its old keys until the next start, so run `stop`, then `start`.
- To forget the keys, remove `.local-run/gemini.env`.
- `start` warns, and goes on, when the key holds a space, a quote, or a line break, which is often a paste mistake, or when it does not have the form of a key of AI Studio (`AIza` and 35 more characters). The warning never shows the key.
- Under the free plan, Google may use and read the requests: read the warning in [With AI](#with-ai) before you enter a key of that plan.
- The key is saved in single quotes, so a `$` in it stays as it is. A key that holds a single quote is refused, because the file cannot hold it; no key of AI Studio holds one.
- The model and its two prices come from `deploy/llm-prices.env`, the price file that the Modal deploy also reads. A `GEMINI_MODEL` or price of your shell does not replace them.

## Releases

A published release is one whose `eval/releases/<release_id>/release-manifest.json` is in git ([release command README, Publish](../../eval/release/README.md#publish)). To list them, with the default one and those in the release cache, run:

```bash
deploy/local/local-run.sh releases
```

- **The default** is the release that `eval/releases/pinned-release.txt` names, so it follows each publish after a `git pull`. GitHub's latest release is never used.
- **Another published release:** `deploy/local/local-run.sh start --release <release_id>`. The plan cannot name its size, because only the pinned file records a size.
- **A release folder on your machine,** such as the output of `supportiq-release publish-candidate`: `deploy/local/local-run.sh start --release-folder <folder>`. It is used as it is, without the cache and without a download.
- **The release cache** is `~/.cache/supportiq/releases/<release_id>/`, or the folder that `SUPPORTIQ_RELEASE_CACHE` names. It must be an absolute path, and on macOS it must lie in your home folder. The download command of the [release download design](../design/release-download-and-modal-deploy.md#download), `supportiq-release download-release`, downloads the release once, checks every file against the manifest in git, and only then renames it into the cache, so a later start needs no network for it. `start` runs that command in a container of the uv image and keeps its packages in the Docker volume `supportiq-local_release-tool`.
- **Never copy a folder into the release cache by hand.** A copied folder skips the comparison of its manifest with the one in git. Use `--release-folder <folder>` for a release folder that is already on your machine.
- **A token is optional.** The repository is public, so the release downloads without one, through the direct link of its archive, its download URL on GitHub. When the download fails with status 5 and a message above it that names `SUPPORTIQ_RELEASE_TOKEN`, GitHub refused that link: set `SUPPORTIQ_RELEASE_TOKEN` in your shell, and the download goes through the GitHub API instead. It goes to the download command by name only, and is never written to a file.

## Logs, status, and stop

```bash
deploy/local/local-run.sh logs
deploy/local/local-run.sh logs backend
deploy/local/local-run.sh status
deploy/local/local-run.sh stop
```

- `logs` follows the logs of every part, and `logs <part>` those of one part: `postgres`, `backend-setup`, `backend`, `frontend`, `ai-service`, or `otel-lgtm`. Ctrl+C ends only the viewing; the parts keep running.
- `status` lists each part with its state, its health, and its port.
- `stop` removes the containers and keeps the database volume, so the next start finds your data. With nothing running, it says so.

## Run the backend tests against the local database

The local PostgreSQL lets you run every test of `backend` without installing PostgreSQL. After the [backend Set up](../../backend/README.md#set-up) steps 1 and 4, while the local run runs, run this in `backend/`:

```bash
DATABASE_URL_OWNER="postgresql+asyncpg://supportiq_owner:$(sed -n 's/^LOCAL_DB_OWNER_PASSWORD=//p' ../.local-run/secrets.env)@127.0.0.1:$(cat ../.local-run/db-port)/supportiq" \
DATABASE_URL_APP="postgresql+asyncpg://supportiq_app:$(sed -n 's/^LOCAL_DB_APP_PASSWORD=//p' ../.local-run/secrets.env)@127.0.0.1:$(cat ../.local-run/db-port)/supportiq" \
uv run pytest
```

Each test worker creates and drops its own database, so the tests never touch the data of the local run.

## Compose without the script

Once `.local-run/secrets.env` exists, the same project also runs with Compose alone, in the repository root:

```bash
docker compose --file deploy/local/compose.yaml --env-file deploy/local/local-run.env --env-file .local-run/secrets.env up --build --wait
```

This builds the images in parallel, asks nothing, and does not check the ports or record the port of PostgreSQL. It runs the mode without AI only. For the profiles `ai` and `observability`, use the script: it sets the release folder, the price file, the key, and your user for `ai-service`, the telemetry settings of `backend` and `ai-service`, the Grafana links of `frontend`, and the Grafana password for `otel-lgtm`, which Compose alone leaves unset. `compose.yaml` names `TELEMETRY_EXPORTER`, `OTLP_ENDPOINT`, and the three `VITE_GRAFANA_` links without a value, so Compose alone passes their values from your shell: unset them before you run it.

## Remove the local data

One machine has one local run and one local database, whichever folder of the repository started it, such as another clone or git worktree. `status`, `stop`, and `logs` act on it from any folder, while `.local-run/` with its passwords stays per folder. So before you remove the database, check that no other folder uses it: its `.local-run/secrets.env` does not open a new one.

`stop` deletes nothing. To start again from an empty database, run these yourself, in the repository root:

```bash
deploy/local/local-run.sh stop
docker volume rm supportiq-local_postgres-data
rm -r .local-run
```

Stop first, because Docker removes no volume that a container still uses. Remove the volume and `.local-run/` together: new passwords in a new `secrets.env` do not open the database of the old volume. Removing `.local-run/` also removes the saved Gemini key. To also remove the images, run `docker image rm supportiq-local-backend supportiq-local-frontend supportiq-local-ai-service`. The packages of the download command stay in their own volume, which `docker volume rm supportiq-local_release-tool` removes; the next download installs them again. The release cache stays too: remove `~/.cache/supportiq/releases/<release_id>/`, or the folder of `SUPPORTIQ_RELEASE_CACHE`, to download that release again.

## When something fails

| Message | What to do |
|---|---|
| `port … on 127.0.0.1 is taken` | Stop what uses the port, such as a dev server on 5173. For PostgreSQL, set `LOCAL_DB_PORT` to a free port |
| `Docker does not run` | Start Docker Desktop, or run `colima start` |
| `Docker Compose 2.20.2 or later is needed` or `Docker Engine 25 or later is needed` | Update Docker; the message names the version that you have |
| `ai-service needs Docker with … MiB of memory or more`, or `ai-service ran out of memory` | Give Docker more memory, as the message says, or start with `--without-ai` |
| `ai-service needs a Gemini API key, and none is set or saved` | Run `set-key` in a terminal, or start in a terminal without `--yes` to get the key prompt, or start with `--without-ai` |
| `the judge of ai-service needs a Gemini API key of its own, and none is set or saved` | Create a key in another Google Cloud project, then run `set-key` in a terminal and press Enter alone at the first prompt to keep the key of the drafts, or set `JUDGE_GEMINI_API_KEY`, or start with `--without-ai` |
| `the Gemini key of the judge is the same as the Gemini key of the drafts` | Create a key of the judge in another Google Cloud project, and enter it with `set-key` or `JUDGE_GEMINI_API_KEY` |
| `Warning: the Gemini key …` | Check the key; replace it with `set-key`. Ignore the warning of the form when you are sure |
| `eval/releases/pinned-release.txt is missing` or `… are out of step` | Run `git pull`, or start with `--release <release_id>` or `--without-ai` |
| `… did not download because of a network failure` | Try again when the network works, or start with `--without-ai`. The cache is unchanged |
| `… failed its check` | The downloaded release differs from its manifest in git, and nothing was kept. Start with `--without-ai`, and tell the project lead |
| `the release cache … lies outside your home folder` | Set `SUPPORTIQ_RELEASE_CACHE` to a folder in your home folder, or unset it |
| `ai-service refused the cached release …` | Remove that folder of the cache; the next start downloads the release again |
| `.local-run/secrets.env is missing, but the volume … holds the database of an earlier start` | Only the passwords of that start open the database. When another folder of the repository still has its `.local-run/`, start there; otherwise remove the local data as above, then start again |
| `do not run it as root or with sudo` | Run it again as your normal user |
| `the local run already runs in another mode` | Run `stop`, then `start` with the options you want |
| `a part did not get ready` | Read its log with `logs <part>`, then run `stop`. When `logs backend-setup` shows a password failure, another folder of the repository created the local database: start there, or remove the local data as above |
| `ai-service did not get ready, so backend and frontend were not started` | Read `logs ai-service`: a `release.invalid` line names the reason, such as `file_unlisted` for an extra file in the release folder. Then run `stop` |
| `another start holds .local-run/start.lock` | Wait for the other start, or remove that folder when no start runs |
| `smoke-check.sh observability` says that Grafana has no dashboard `supportiq-…`, or that the home dashboard is not System overview | Read `logs otel-lgtm` for the error of the dashboard provisioning. Telemetry still arrives; only the dashboards are missing |
| `.local-run/secrets.env lacks …` | Add the missing line, or remove the local data as above |
