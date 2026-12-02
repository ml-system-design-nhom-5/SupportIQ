# ADR-0037: Archiving baseline runs and deleting `pipeline/`, `artifacts/`, and root `tests/`

- **Status:** Accepted
- **Date:** 2026-12-01
- **Deciders:** Project lead
- **Related:** [ADR-0018](0018-hosting-of-ai-service-on-modal.md#artifact-store), [ADR-0021](0021-repository-layout-and-ai-ml-migration.md), [ADR-0028](0028-repository-layout-for-the-pull-request-into-main.md), [ADR-0031](0031-retiring-apps-and-the-evaluation-runners-of-main.md), [ADR-0032](0032-deleting-the-intent-policy-file-of-main.md), [ADR-0033](0033-deleting-the-scripts-folder-of-main.md), [ADR-0036](0036-intent-model-fit3-v19-release.md), [workflow rules](../rules/workflow.md#design-first-gate), [data and ML rules](../rules/data-and-ml.md#models-and-artifacts), [testing rules](../rules/testing.md), issues [#32](https://github.com/ml-system-design-nhom-5/SupportIQ/issues/32), [#34](https://github.com/ml-system-design-nhom-5/SupportIQ/issues/34), [#42](https://github.com/ml-system-design-nhom-5/SupportIQ/issues/42), and [#49](https://github.com/ml-system-design-nhom-5/SupportIQ/issues/49)

## Context

[ADR-0028](0028-repository-layout-for-the-pull-request-into-main.md#kept-parts-of-main) and [ADR-0031](0031-retiring-apps-and-the-evaluation-runners-of-main.md#what-is-retired) kept `pipeline/`, `artifacts/`, `tests/`, and `pytest.ini` from `main` at their paths while retiring `apps/`, `scripts/` ([ADR-0033](0033-deleting-the-scripts-folder-of-main.md)), and `apps/core_backend/config/policies/intent_policy.v2.json` ([ADR-0032](0032-deleting-the-intent-policy-file-of-main.md)).

Checked on 2026-12-01 against the repository documents and configuration:

- **What runs in production and local Docker never reads them.** No file of `frontend/`, `backend/`, `ai-service/`, `contracts/`, `deploy/`, or `eval/release/` imports `pipeline/` or reads `artifacts/`. Both `ai-service` and `eval/release/` forbid importing `pipeline` with `import-linter` ([ADR-0028, Imports](0028-repository-layout-for-the-pull-request-into-main.md#imports)).
- **Serving releases use `ml/runs/` and GitHub Releases.** The pinned release `release-2026-12-01-01` ([pinned file](../../eval/releases/pinned-release.txt)) serves DistilBERT intent model `fit3-v19` ([ADR-0036](0036-intent-model-fit3-v19-release.md)), whose small run record lives in `ml/runs/fit3-v19/` alongside `ml/runs/distilbert_cv/` (`v1.0.0`).
- **Baseline runs already exist on disk and are archived on GitHub Releases.** The Bitext preparation run `03-11-2026-02` (`44,884` raw samples, `44,601` cleaned, `37,911` train, `6,690` test) and the 3-baseline training and ML evaluation runs `03-11-2026-00` (`multinomial_nb`, `logistic_regression`, and `linear_svm`, with `linear_svm__C=1.0` winning at 10-fold CV Macro-F1 `0.9903` and hold-out test Macro-F1 `0.9916`) are recorded in `artifacts/preparation/03-11-2026-02/`, `artifacts/training/03-11-2026-00/`, and `artifacts/evaluation/03-11-2026-00/`. On 2026-12-01, those three run directories were packaged into `baselines-03-11-2026-00.tar.gz` (SHA-256 `04e9dfd784d3bfd2614d6a144b4d05bb8b394e30077631ae7b1c801764904887`, updated on 2026-12-02 to include the three reproduced `bundle.joblib` weights) and published to GitHub Release [baselines-03-11-2026-00](https://github.com/ml-system-design-nhom-5/SupportIQ/releases/tag/baselines-03-11-2026-00). The raw and processed Bitext CSV files under `data/datasets/` are git-ignored by `.gitignore` and are not present in a clean clone.
- **Root `tests/` and `pytest.ini` exist solely for `pipeline/`.** After [ADR-0031, PR #47](0031-retiring-apps-and-the-evaluation-runners-of-main.md#pr-47), `tests/` holds 16 files (`README.md`, `conftest.py`, `unit/.gitkeep`, and 13 unit test files in `tests/unit/`), none of which runs in CI ([ADR-0031, Technical debt](0031-retiring-apps-and-the-evaluation-runners-of-main.md#technical-debt), item 2). Removing `pipeline/` without removing `tests/` and `pytest.ini` would leave broken tests at the repository root.
- **Placeholder normalization reference ([DATA-59](../rules/data-and-ml.md#models-and-artifacts)).** [ADR-0031, What is retired](0031-retiring-apps-and-the-evaluation-runners-of-main.md#what-is-retired), statement 2, kept `pipeline/preparation/preprocessing.py` as the reference for issue [#49](https://github.com/ml-system-design-nhom-5/SupportIQ/issues/49) (`ai-service` placeholder normalization before classification).
- **Hook exclusions and documentation references.** `.pre-commit-config.yaml` excludes `(artifacts|pipeline|tests)/` and `pytest.ini` via `outside-kept-parts`, `.gitattributes` sets `artifacts/** -text`, `.gitignore` ignores `/artifacts/training/`, and active documentation ([README.md](../../README.md#repository-layout), [AGENTS.md](../../AGENTS.md), [ml/README.md](../../ml/README.md#training-code), [eval/README.md](../../eval/README.md), [docs/overview.md](../overview.md#parts-of-the-system), [repository checks](../guides/repository-checks.md)) links to or describes these paths.

## Decision drivers

1. **Traceability and preservation:** Existing 3-baseline training and evaluation artifacts (`03-11-2026-02`, `03-11-2026-00`) must be archived to GitHub Releases before deletion, and all deleted files must remain readable in git history.
2. **Safety and repository hygiene:** Removing `pipeline/`, `artifacts/`, and root `tests/` must not alter any served asset, contract, or release manifest, and must leave no dangling relative links or stale hook exclusions in CI (`markdownlint-cli2` and `pre-commit`).
3. **One clean codebase:** Keep only active, rule-governed components (`frontend/`, `backend/`, `ai-service/`, `contracts/`, `ml/`, `eval/`, `deploy/`, `data/`, `docs/`) on the default branch.

## Considered options

1. Archive existing baseline runs (`03-11-2026-02`, `03-11-2026-00`) to a GitHub Release, then delete `pipeline/`, `artifacts/`, `tests/`, and `pytest.ini`, reading `pipeline/preparation/preprocessing.py` from git history when issue `#49` runs.
2. Delete `artifacts/` only after archiving it, keeping `pipeline/`, `tests/`, and `pytest.ini` in the repository.
3. Keep `pipeline/`, `artifacts/`, `tests/`, and `pytest.ini` at their paths, as [ADR-0031](0031-retiring-apps-and-the-evaluation-runners-of-main.md) states (do nothing).

## Decision

We adopt option 1. The statements below are normative.

```mermaid
flowchart TD
    ART["Existing baseline artifacts:<br/>preparation 03-11-2026-02,<br/>training and evaluation 03-11-2026-00"] -->|"1. Package archive outside repo"| PKG["baselines archive (.tar.gz or .zip)"]
    PKG -->|"2. Upload to archival GitHub Release"| GH["GitHub Release asset<br/>(pinned-release.txt unchanged)"]
    GH -->|"3. Acceptance of ADR-0037"| DEL["Delete pipeline/, artifacts/,<br/>tests/, and pytest.ini"]
    DEL -->|"4. Update hooks, .gitignore,<br/>.gitattributes, and active docs"| CI["pre-commit and markdownlint-cli2 pass"]
```

1. **Archive verified before deletion.** `artifacts/preparation/03-11-2026-02/`, `artifacts/training/03-11-2026-00/`, and `artifacts/evaluation/03-11-2026-00/` are archived as `baselines-03-11-2026-00.tar.gz` (SHA-256 `04e9dfd784d3bfd2614d6a144b4d05bb8b394e30077631ae7b1c801764904887`) on GitHub Release [baselines-03-11-2026-00](https://github.com/ml-system-design-nhom-5/SupportIQ/releases/tag/baselines-03-11-2026-00) ([ADR-0018, Artifact store](0018-hosting-of-ai-service-on-modal.md#artifact-store)). Do not modify [`eval/releases/pinned-release.txt`](../../eval/releases/pinned-release.txt); `ai-service` continues serving DistilBERT releases through the release pipeline.
2. **Delete `pipeline/`, `artifacts/`, `tests/`, and `pytest.ini`.** After step 1 and acceptance of this ADR, remove `pipeline/`, `artifacts/`, root `tests/`, and `pytest.ini` from the tree.
3. **Preserve history and reference paths.** Every deleted file remains readable in git history (for example via `git show HEAD~1:pipeline/preparation/preprocessing.py` or the pinned merge commit). Issue [#49](https://github.com/ml-system-design-nhom-5/SupportIQ/issues/49) uses `pipeline/preparation/preprocessing.py` from git history as its DATA-59 reference unless copied before deletion.
4. **Update hooks, ignore rules, and documentation in the same PR.** Remove `(artifacts|pipeline|tests)/` and `pytest\.ini$` from `outside-kept-parts` in `.pre-commit-config.yaml`, remove `artifacts/** -text` from `.gitattributes`, remove `/artifacts/training/` from `.gitignore`, and update all active documents that link to or instruct running removed paths ([README.md](../../README.md#repository-layout), [AGENTS.md](../../AGENTS.md), [ml/README.md](../../ml/README.md#training-code), [eval/README.md](../../eval/README.md), [docs/overview.md](../overview.md#parts-of-the-system), and [repository checks](../guides/repository-checks.md)). Existing `ml/runs/` records and accepted ADRs keep their historical facts unchanged, except broken relative links if any are flagged by `markdownlint-cli2`.
5. **Do not remove `data/`.** Keep `data/raw/kb/`, `data/benchmarks/escalation/`, and other committed files in `data/` unchanged, because `eval/` and frozen benchmark records depend on them.

### Passages of other ADRs that this ADR replaces

| Passage | Replaced by |
|---|---|
| [ADR-0031, What is retired](0031-retiring-apps-and-the-evaluation-runners-of-main.md#what-is-retired), statements 2 and 4: keeping `artifacts/`, `pytest.ini`, and the remaining files of `pipeline/` and `tests/` | Statements 2 and 3 |
| [ADR-0031, Checks and CI](0031-retiring-apps-and-the-evaluation-runners-of-main.md#checks-and-ci), statement 3: excluding `artifacts/`, `pipeline/`, `tests/`, and `pytest.ini` | Statement 4 |
| [ADR-0031, Technical debt](0031-retiring-apps-and-the-evaluation-runners-of-main.md#technical-debt), item 2: CI workflow for the 13 root `tests/unit/` files | Closed by deletion of `pipeline/` and `tests/` (item 1 for DATA-59 in `ai-service` remains open under `#49`) |
| [ADR-0031, Validation](0031-retiring-apps-and-the-evaluation-runners-of-main.md#validation): validation checks for `pipeline/`, `artifacts/`, and root `tests/` | [Validation](#validation) |
| [ADR-0028, Kept parts of `main`](0028-repository-layout-for-the-pull-request-into-main.md#kept-parts-of-main), statement 1: keeping `pipeline/`, `artifacts/`, `tests/`, and `pytest.ini` | Statement 2 |

The rest of [ADR-0028](0028-repository-layout-for-the-pull-request-into-main.md) and [ADR-0031](0031-retiring-apps-and-the-evaluation-runners-of-main.md), and all of [ADR-0032](0032-deleting-the-intent-policy-file-of-main.md), [ADR-0033](0033-deleting-the-scripts-folder-of-main.md), and [ADR-0036](0036-intent-model-fit3-v19-release.md), still hold.

## Consequences

### Positive

- Removes unlinted historical files (`artifacts/`, `pipeline/`, root `tests/`, and `pytest.ini`), their `.pre-commit-config.yaml` exclusions, and the technical-debt item for root `tests/` outside CI.
- Preserves the verified 3-baseline run artifacts (`03-11-2026-02` and `03-11-2026-00`) in GitHub Releases and keeps `ml/runs/` small and clean in git.
- Leaves `frontend/`, `backend/`, `ai-service/`, `eval/`, `contracts/`, and `deploy/` untouched at runtime.

### Negative

- Running offline ML preparation, baseline training, `run_evaluation.py --mode ml`, or `run_comparison.py` requires checking out the pre-deletion commit from git history or recreating those runners under `ml/` or `eval/`.
- Historical documents (`docs/AI_PIPELINE_METRIC_IMPROVEMENTS.md`, `docs/autoeval.md`, `docs/guides/evaluation-evidence.md`, and accepted ADRs) continue to reference `pipeline/` and `artifacts/` as historical records.
- Issue [#49](https://github.com/ml-system-design-nhom-5/SupportIQ/issues/49) must retrieve `pipeline/preparation/preprocessing.py` from git history rather than reading it from the working tree.

### Follow-ups

- Verified the archival asset `baselines-03-11-2026-00.tar.gz` (`sha256:04e9dfd784d3bfd2614d6a144b4d05bb8b394e30077631ae7b1c801764904887`) on GitHub Release [baselines-03-11-2026-00](https://github.com/ml-system-design-nhom-5/SupportIQ/releases/tag/baselines-03-11-2026-00) (initially published on 2026-12-01 and refreshed with `bundle.joblib` weights on 2026-12-02).
- Delete `pipeline/`, `artifacts/`, root `tests/`, and `pytest.ini`, and update `.pre-commit-config.yaml`, `.gitattributes`, `.gitignore`, and the affected docs in the cleanup PR.
- Update issue [#42](https://github.com/ml-system-design-nhom-5/SupportIQ/issues/42) and add a note on issue [#49](https://github.com/ml-system-design-nhom-5/SupportIQ/issues/49) with the commit hash holding `pipeline/preparation/preprocessing.py`.

## Pros and cons of the options

### Option 1: Archive baseline runs and delete `pipeline/`, `artifacts/`, `tests/`, and `pytest.ini`

- Good, because the baseline models and evaluation evidence are safely archived on GitHub Releases while the repository keeps only active, CI-checked components.
- Bad, because reproducing or extending ML training and offline evaluation pipelines later requires restoring scripts from git history or authoring new runners under `ml/` or `eval/`.

### Option 2: Delete `artifacts/` only, keeping `pipeline/`, `tests/`, and `pytest.ini`

- Good, because `pipeline/` CLI tools (`run_training.py`, `run_evaluation.py`) and the DATA-59 reference file remain in the working tree.
- Bad, because `pipeline/` and root `tests/` still carry unlinted legacy code without a lockfile or CI coverage, and `pipeline/configs/comparison.json` points into the deleted `artifacts/` folder.

### Option 3: Keep `pipeline/`, `artifacts/`, `tests/`, and `pytest.ini`

- Good, because no code, link, or accepted ADR changes.
- Bad, because historical binaries, manifests, and unmaintained test exclusions remain permanently in the working tree even though serving uses `ai-service` releases.

## Validation

1. GitHub Release [baselines-03-11-2026-00](https://github.com/ml-system-design-nhom-5/SupportIQ/releases/tag/baselines-03-11-2026-00) verified with asset `baselines-03-11-2026-00.tar.gz` (`sha256:04e9dfd784d3bfd2614d6a144b4d05bb8b394e30077631ae7b1c801764904887`, refreshed on 2026-12-02 with reproduced `bundle.joblib` weights).
2. After the cleanup PR lands, `git ls-tree -r --name-only HEAD -- pipeline artifacts tests pytest.ini` prints nothing.
3. `pre-commit run --all-files --hook-stage manual` passes cleanly, including `markdownlint-cli2` relative link checks.
4. Component checks and tests (`contracts`, `backend`, `ai-service`, `eval/release`, `frontend`) pass without modification.
5. Revisit when future ML training or offline evaluation runners are added under `ml/` or `eval/` (for [#32](https://github.com/ml-system-design-nhom-5/SupportIQ/issues/32) or [#34](https://github.com/ml-system-design-nhom-5/SupportIQ/issues/34)).

## Open questions

None.
