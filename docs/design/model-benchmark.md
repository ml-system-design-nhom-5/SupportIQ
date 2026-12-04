# Design: Offline multi-model intent benchmark in `eval/`

- **Status:** Approved
- **Owner:** ML engineer
- **Reviewers:** project lead, RAG engineer
- **Last reviewed:** 2026-12-02
- **Related:** [Requirements](../product/requirements.md#5-quality-requirements) (FR-01, FR-05, ESC-01, NFR-01, NFR-02, NFR-05, NFR-08, CST-01), [DATA-20 to DATA-35](../rules/data-and-ml.md#splits-and-evaluation-protocol), [DATA-42 to DATA-48](../rules/data-and-ml.md#evaluation-and-reporting), [DATA-59](../rules/data-and-ml.md#models-and-artifacts), [PY-01 to PY-28](../rules/python.md), [WF-01, WF-27](../rules/workflow.md#design-first-gate), [ARCH-08](../rules/architecture.md#component-boundaries), [ADR-0018](../decisions/0018-hosting-of-ai-service-on-modal.md#artifact-store), [ADR-0026](../decisions/0026-frozen-intent-scenario-set.md), [ADR-0036](../decisions/0036-intent-model-fit3-v19-release.md), [ADR-0037](../decisions/0037-deleting-pipeline-artifacts-and-root-tests.md), [ADR-0043](../decisions/0043-judge-budget-live-cadence-and-training-free-intent.md), [eval README](../../eval/README.md)

## Summary

After [ADR-0037](../decisions/0037-deleting-pipeline-artifacts-and-root-tests.md) removed `pipeline/` and `artifacts/`, no CLI tool in the repository runs a side-by-side terminal comparison of the 3 archived linear baselines (`multinomial_nb`, `logistic_regression`, `linear_svm`), the Hugging Face pretrained intent model [`abdulmuinnn/supportpilot-distilbert`](https://huggingface.co/abdulmuinnn/supportpilot-distilbert), and `Fit3` (`fit3-v19`). This design adds an isolated benchmark runner under `eval/model-benchmark/` that downloads or reads verified model artifacts, evaluates all available models under identical blind rules on [`data/benchmarks/intent/v2/`](../../data/benchmarks/intent/v2/AUTHORING.md) (plus an optional local Bitext hold-out CSV), and prints concise comparison tables and an 8-dimension coverage table directly to the terminal with minimal log noise.

## Goals and non-goals

### Goals

- Compare 5 intent classifiers (`multinomial_nb`, `logistic_regression`, `linear_svm`, `abdulmuinnn/supportpilot-distilbert`, and `Fit3`) on the exact same inputs, hardware settings, and routing thresholds (plus optional `v1.0.0` via `--include-v1`).
- Enforce strict objectivity: no test-time tuning, no fabricated probabilities for margin-only models (`LinearSVC`), explicit disclosure of missing artifacts (`MISSING`) and training provenance (`DATA-24` overlap checks when manifests exist), and zero fabricated scores for non-ML system dimensions.
- Print compact, readable ASCII/Unicode tables to `stdout` while suppressing third-party `transformers`, Hugging Face Hub, and PyTorch progress/info log clutter.
- Keep `eval/release/` dependencies, `uv.lock`, and CI untouched ([eval/release README](../../eval/release/README.md)).

### Non-goals

- Modifying `ai-service/`, `backend/`, `frontend/`, or `contracts/`.
- Training models, tuning thresholds (`τ`, `δ`), or changing [`eval/releases/pinned-release.txt`](../../eval/releases/pinned-release.txt).
- Measuring Retrieval (`NFR-03`), manual LLM Grounding (`NFR-04`), end-to-end cost (`NFR-08`), or handling-time value (`NFR-11`) from classifier weights alone; those dimensions are reported as `NOT_EVALUATED` unless backed by an explicit, separately specified record.

## Background

- The 3 baseline bundles from run `03-11-2026-00` (`multinomial_nb`, `logistic_regression`, `linear_svm`) are archived on GitHub Release [baselines-03-11-2026-00](https://github.com/ml-system-design-nhom-5/SupportIQ/releases/tag/baselines-03-11-2026-00) as `baselines-03-11-2026-00.tar.gz` (SHA-256 `04e9dfd784d3bfd2614d6a144b4d05bb8b394e30077631ae7b1c801764904887`). Because those `bundle.joblib` files pickled classes from deleted `pipeline.*` modules, loading them requires a restricted safe class remapper in `eval/model-benchmark/` rather than restoring `pipeline/`.
- `Fit3` (`fit3-v19`) is published as `fit3-v19.zip` on GitHub Pre-release `fit3-v19` and documented in [`ml/runs/fit3-v19/`](../../ml/runs/fit3-v19/README.md).
- `abdulmuinnn/supportpilot-distilbert` is loaded directly from Hugging Face Hub (or overridden with `--hf-model`).
- [`data/benchmarks/intent/v2/`](../../data/benchmarks/intent/v2/AUTHORING.md) is committed in the repository (`164` labelled clean cases across 46 intents, `480` noisy cases in `ml_noise.jsonl`, and `72` out-of-scope/vague/multi-intent cases in `ml_oos.jsonl`). Raw Bitext hold-out CSVs are git-ignored and absent from a fresh clone.

## Design

### Components and responsibilities

Create one standalone uv project under `eval/model-benchmark/` (leaving `eval/release/` untouched):

- `eval/model-benchmark/pyproject.toml` and `uv.lock`: declares runtime dependencies (`scikit-learn`, `joblib`, `numpy`, `transformers`, plus Linux CPU `torch` in its optional/platform group matching `ai-service`) and dev checks (`ruff`, `pyright`, `pytest`). Every dependency follows `WF-27` and `PY-02`.
- `model_adapters.py`: uniform adapter interface `IntentEvaluatorModel` returning `(predicted_label, probability_distribution_or_none, score_kind)`. Uses a custom restricted `pickle.Unpickler` / `joblib` loader for legacy baseline bundles (`MultinomialNB`, `LogisticRegression`, `LinearSVC`), and Hugging Face `AutoTokenizer` + `AutoModelForSequenceClassification` for `Fit3` and the HF pretrained model (plus optional `v1.0.0`), validating all labels against [`contracts/schemas/IntentLabel.yaml`](../../contracts/schemas/IntentLabel.yaml).
- `metrics.py`: pure computation functions (no I/O, no `print`) for:
  - **ML Quality:** `Macro-F1 (46 intents)`, `In-scope Macro-F1 (12 intents)`, `Accuracy`, `Supported vs Unsupported Accuracy (FR-05)`, and calibration metrics (`ECE` with 15 bins, `NLL`, `Brier score`) only when `score_kind == "probabilities"` (`N/A` for `LinearSVC`).
  - **ML Robustness & Guardrails:** `Clean Macro-F1`, `Noisy Macro-F1`, `Noisy Drop` (`clean - noisy`), `OOD Flagged Rate` on `ml_oos.jsonl`, and `Unsafe Drafts` using fixed un-tuned routing thresholds (`τ = 0.70`, `δ = 0.10`, and `sensitive_intents` from [`ai-service/routing/main-untuned-v2/routing.json`](../../ai-service/routing/main-untuned-v2/routing.json)).
  - **Leakage & Latency:** `Overlap %` (token Jaccard `>= 0.7` against model training rows when a training manifest is available), CPU single-request latency (`p50_ms`, `p95_ms`, batch=1 after 20 warmup requests), and batch throughput (`items/sec`, batch=64).
- `table_renderer.py`: pure string-formatting functions producing clean fixed-width tables written once to `sys.stdout` (compliance with `PY-28`: no scattered `print` debugging calls), with a `--verbose` flag defaulting to off and third-party logger levels clamped to `ERROR`.
- `cli.py`: parses model sources (`--baselines-path` / GitHub Release cache, `--hf-model`, `--fit3-path` / GitHub Release cache), optional training-free `fit3-v19` calibration flags (`--normalize-text` WordPiece smart-quote/repeat/safe 1-edit spell normalization and `--bge-prior` uncertainty-gated zero-shot `BAAI/bge-small-en-v1.5` label probability mixing per [ADR-0043](../decisions/0043-judge-budget-live-cadence-and-training-free-intent.md)), runs all checks deterministically on CPU with fixed thread count (`--threads 4`), and prints Tables 1–2 (`Table 1: ML Quality & Calibration` and `Table 2: ML Robustness, Safety & CPU Latency`). System-wide coverage (`Table 3` / 10-row NFR matrix) was moved into its own CLI `supportiq-system-eval` in [Three-tier NFR evaluation design](three-tier-nfr-evaluation.md).

### Flow

```mermaid
flowchart TD
    CLI["CLI: eval/model-benchmark"] --> ENV["Silence third-party HF/Torch logs"]
    ENV --> DATA["Load frozen intent/v2 sets (164 cases, 480 noise, 72 OOD)"]
    DATA --> LOOP["For each configured model (Baselines x3, HF, Fit3)"]
    LOOP --> CHECK{"Artifact present and<br/>label taxonomy valid?"}
    CHECK -- "no: missing or mismatched labels" --> NA["Record MISSING / INCOMPATIBLE status"]
    CHECK -- "yes" --> INF["Run deterministic CPU inference + latency benchmark"]
    INF --> ROUTE["Apply fixed thresholds (tau=0.70, delta=0.10)<br/>for models with probabilities; N/A for margin-only"]
    NA --> TBL["Render 3 clean tables to stdout"]
    ROUTE --> TBL
```

### Data and contracts

No API contract changes. Read-only consumer of:

- [`contracts/schemas/IntentLabel.yaml`](../../contracts/schemas/IntentLabel.yaml) (canonical 46 intent labels)
- [`data/benchmarks/intent/v2/`](../../data/benchmarks/intent/v2/AUTHORING.md) (`cases.jsonl`, `ml_oos.jsonl`, `ml_noise.jsonl`)
- [`ai-service/routing/main-untuned-v2/routing.json`](../../ai-service/routing/main-untuned-v2/routing.json) (fixed reference thresholds `τ=0.70`, `δ=0.10`)
- Historical note: [`eval/releases/release-2026-12-01-01/gate-run.json`](../../eval/releases/release-2026-12-01-01/gate-run.json) is now consumed by `supportiq-system-eval` ([Three-tier NFR evaluation design](three-tier-nfr-evaluation.md)) rather than `supportiq-benchmark`.

### Errors and guardrails

| Failure | Behavior | Test |
|---|---|---|
| Missing model archive or local path | Mark model row as `MISSING` in tables without halting other models and without fabricating numbers | Unit test with missing path fixture |
| HF or custom model taxonomy lacks or renames one of the 46 labels | Mark unmapped count explicitly or refuse ranking (`INCOMPATIBLE`) instead of silent label guessing | Unit test with mismatched `id2label` fixture |
| Unsafe pickle class outside allow-list in `.joblib` bundle | Custom `Unpickler.find_class` allows only explicit sklearn/numpy/stub `IntentModelBundle` classes and raises typed `BenchmarkError` otherwise | Unit test rejecting arbitrary pickle globals |
| Margin-only model (`LinearSVC`) | Output `N/A` for `ECE`, `NLL`, `Brier`, and probability-threshold routing instead of inventing calibrated probabilities | Unit test checking `LinearSVC` metric output |
| Benchmark text file checksum mismatch | Verify `data/benchmarks/intent/v2/manifest.json` hashes before evaluation and abort on tampering | Unit test with corrupted checksum |

## Alternatives considered

- **Add `scikit-learn` and `torch` into `eval/release/`.** Rejected: bloats the release CLI lockfile, breaks `eval/release` scope, and mixes research benchmarking with production release verification (`eval/release/README.md`).
- **Restore `pipeline/` from git history.** Rejected: reverses [ADR-0037](../decisions/0037-deleting-pipeline-artifacts-and-root-tests.md) and reintroduces unlinted legacy modules without a lockfile.
- **Evaluate models only from stored JSON summaries.** Rejected: `Fit2`, the HF model, and the 3 baselines were not evaluated side by side on `intent/v2` under identical thresholds, which would create unfair comparisons or unverified claims.

## Testing and evaluation

- Unit tests under `eval/model-benchmark/tests/unit/` using fake classifiers and synthetic fixtures: metric calculations (`Macro-F1`, `ECE`, `Noisy Drop`, `Unsafe Drafts`), restricted unpickler safety, missing-model `MISSING` table rendering, and clean stdout output with minimal logs.
- Tool checks matching `PY-03` (`ruff format --check`, `ruff check`, `pyright`, `pytest --disable-socket` for unit tests).
- No Bitext test rows are tuned or modified (`DATA-23`, `DATA-25`).

## Observability

Structured deterministic stdout tables only (`--json-out` optional flag to export machine-readable results outside git). Third-party warnings and progress bars are suppressed by default so terminal output stays readable.

## Security and privacy

- Only synthetic benchmarks (`data/benchmarks/intent/v2/`) and optional synthetic local Bitext splits are read.
- Restricted `pickle.Unpickler` blocks arbitrary code execution when loading legacy `bundle.joblib` files from the verified release archive (`sha256:04e9dfd784d3bfd2614d6a144b4d05bb8b394e30077631ae7b1c801764904887`).
- No secrets, `.env` files, or external LLM calls are used.

## Rollout

1. Create `eval/model-benchmark/` with `pyproject.toml`, unit tests, and the clean terminal CLI runner.
2. Run unit tests and linters (`ruff`, `pyright`, `pytest`) cleanly in an environment with dependencies synced.
3. Run the live benchmark in WSL2/Linux against the downloaded artifacts (`baselines-03-11-2026-00`, `abdulmuinnn/supportpilot-distilbert`, and `fit3-v19`).

## Open questions

- None — all default benchmark candidates resolve from committed repo data, Hugging Face Hub, or GitHub Releases (with optional `v1.0.0` via `--include-v1`).
