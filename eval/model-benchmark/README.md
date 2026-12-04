# Offline multi-model intent & NFR-03 retrieval benchmark

`eval/model-benchmark/` compares SupportIQ's 3 archived linear baselines (`multinomial_nb`, `logistic_regression`, `linear_svm`), [`abdulmuinnn/supportpilot-distilbert`](https://huggingface.co/abdulmuinnn/supportpilot-distilbert), and `Fit3` (`fit3-v19`) via `supportiq-benchmark` ([intent design](../../docs/design/model-benchmark.md)), and runs automated `NFR-03` retrieval and source-lifecycle evaluation via `supportiq-retrieval-eval` ([retrieval design](../../docs/design/retrieval-eval-nfr03.md)). Whole-system NFR aggregation lives separately in [`eval/system-eval/`](../system-eval/README.md) ([three-tier evaluation design](../../docs/design/three-tier-nfr-evaluation.md)).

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

## 1. Run ML evaluation (`supportiq-benchmark`)

Prints **Table 1** (ML Quality & Calibration) and **Table 2** (ML Robustness, Safety & CPU Latency) on [`data/benchmarks/intent/v2/`](../../data/benchmarks/intent/v2/AUTHORING.md) plus an optional local Bitext hold-out CSV:

```bash
uv run --project eval/model-benchmark --group torch supportiq-benchmark --json-out /tmp/ml-eval.json
```

Useful ML flags:

- `--hf-model <id>`: Override Hugging Face model ID (default `abdulmuinnn/supportpilot-distilbert`).
- `--baselines-path <dir>` / `--fit3-path <dir>`: Use already-extracted local folders instead of downloading from GitHub Releases.
- `--include-v1` / `--v1-path <dir>`: Also evaluate `v1.0.0` DistilBERT.
- `--normalize-placeholders`: Strip numbered placeholder suffixes (for example `[ORDER_ID_1]` to `[ORDER_ID]`, per DATA-59) symmetrically.
- `--normalize-text`: Apply safe English smart-quote cleanup, 3+ repeat collapsing, and conservative 1-edit WordPiece spelling normalization before `fit3-v19` scoring (per ADR-0043).
- `--bge-prior`: Fuse uncertain `fit3-v19` predictions (`top_prob < 0.70`) with temperature-scaled (`tau=0.05`, `w=0.40`) zero-shot `BAAI/bge-small-en-v1.5` label similarity (per ADR-0043).
- `--encoder-path <dir>`: Point directly at an extracted local `BAAI/bge-small-en-v1.5` folder when using `--bge-prior`.
- `--threads <int>`: Lock CPU threads for PyTorch inference (default `4`).
- `--bitext-test <csv>`: Optional path to local Bitext hold-out CSV for additional hold-out metrics.
- `--offline`: Fail rather than download missing remote models.
- `--verbose`: Show third-party download or library logs (suppressed by default).
- `--json-out <path>`: Write structured ML results JSON (input to `supportiq-system-eval --ml-eval`).

## 2. Run retrieval evaluation (`supportiq-retrieval-eval`)

Evaluates `BAAI/bge-small-en-v1.5` (plus optional `Fit3` intent reranking ablation $\lambda = 0.0$ vs $\lambda = 0.15$) against the 1,000-case benchmark in [`data/benchmarks/retrieval/v1/`](../../data/benchmarks/retrieval/v1/AUTHORING.md) and `data/raw/kb/v2.1/approved_kb.v2.1.json`:

```bash
# Freeze real SHA-256 digests in data/benchmarks/retrieval/v1/manifest.json (one-time before commit)
uv run --project eval/model-benchmark supportiq-retrieval-eval --freeze-manifest

# Run Mode A offline retrieval evaluation + export JSON for System Evaluation
uv run --project eval/model-benchmark --group torch supportiq-retrieval-eval \
  --json-out /tmp/retrieval-nfr03.json
```

Useful retrieval flags:

- `--encoder-path <dir>` / `--fit3-path <dir>`: Point directly at local extracted model folders.
- `--no-rerank`: Evaluate content-only BGE retrieval ($\lambda = 0.0$) without loading `fit3-v19`.
- `--ai-service-url <url>` (+ `--service-token`): Mode B live HTTP evaluation calling `POST /v1/analyses`.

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
