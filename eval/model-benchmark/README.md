# Offline multi-model intent benchmark

`eval/model-benchmark/` compares SupportIQ's 3 archived linear baselines (`multinomial_nb`, `logistic_regression`, `linear_svm`), [`abdulmuinnn/supportpilot-distilbert`](https://huggingface.co/abdulmuinnn/supportpilot-distilbert), and `Fit3` (`fit3-v19`) on the same blind benchmark sets ([design doc](../../docs/design/model-benchmark.md)). It prints compact comparison tables directly to the terminal without altering `eval/release/` or any served release.

## Setup (WSL2 / Linux)

Run from the repository root:

```bash
uv lock --project eval/model-benchmark
uv sync --locked --project eval/model-benchmark --group torch
```

On Windows/macOS without Linux `torch`, install dev dependencies to run unit tests with fakes:

```bash
uv sync --project eval/model-benchmark
```

## Run the benchmark

Default run (downloads `baselines-03-11-2026-00.tar.gz`, `fit3-v19.zip`, and `abdulmuinnn/supportpilot-distilbert` into `$HOME/.cache/supportiq/benchmarks/` if not already cached):

```bash
uv run --project eval/model-benchmark --group torch supportiq-benchmark
```

Include a reference gate record, optional `v1.0.0`, or local Bitext hold-out CSV:

```bash
uv run --project eval/model-benchmark --group torch supportiq-benchmark \
  --gate-run eval/releases/release-2026-12-01-01/gate-run.json \
  --include-v1
```

Useful flags:

- `--hf-model <id>`: Override Hugging Face model ID (default `abdulmuinnn/supportpilot-distilbert`).
- `--baselines-path <dir>` / `--fit3-path <dir>`: Use already-extracted local folders instead of downloading from GitHub Releases.
- `--normalize-placeholders`: Strip numbered placeholder suffixes (for example `[ORDER_ID_1]` to `[ORDER_ID]`, per DATA-59) before feeding all models symmetrically.
- `--threads <int>`: Lock CPU threads for PyTorch inference (default `4`).
- `--bitext-test <csv>`: Optional path to local Bitext hold-out CSV for additional hold-out metrics.
- `--offline`: Fail rather than download missing remote models.
- `--verbose`: Show third-party download or library logs (suppressed by default).
- `--json-out <path>`: Write raw structured evaluation results to JSON outside git.

## Checks

Run inside `eval/model-benchmark/`:

```bash
uv run ruff format --check .
uv run ruff check .
uv run pyright
uv run lint-imports
uv run pytest
```

## Dependencies

Every runtime dependency follows [WF-27](../../docs/rules/workflow.md#dependencies):

- `httpx`: Downloads verified GitHub Release archives cleanly over HTTPS with explicit timeouts and safe redirect limits.
- `joblib` and `scikit-learn`: Loads and executes the archived `multinomial_nb`, `logistic_regression`, and `linear_svm` baseline bundles inside a restricted pickle allow-list.
- `numpy`: Fast vector operations inside DistilBERT and sklearn adapters.
- `transformers` and `torch` (CPU index on Linux): Runs `AutoTokenizer` and `AutoModelForSequenceClassification` for DistilBERT models without invoking any training loop.
