# ADR-0036: Cleanup of `artifacts/` and four documents of `main`

- **Status:** Proposed
- **Date:** 2026-11-29
- **Deciders:** Project lead
- **Related:** [ADR-0021](0021-repository-layout-and-ai-ml-migration.md), [ADR-0028](0028-repository-layout-for-the-pull-request-into-main.md) (Kept parts of `main`, statement 1; Documents; Checks), [ADR-0031](0031-retiring-apps-and-the-evaluation-runners-of-main.md), [ADR-0032](0032-deleting-the-intent-policy-file-of-main.md), [ADR-0033](0033-deleting-the-scripts-folder-of-main.md), [documentation pruning design](../design/documentation-pruning.md), [documentation handbook](../README.md#files-and-formatting), [repository checks](../guides/repository-checks.md)

## Context

- Checked on 2026-11-29 at `990345a`, the head of `main`: `artifacts/` holds 1,136 files and 70,307,518 bytes of outputs of the runs of `main`, unchanged since `f6c1473` (`git ls-tree -r -l`, `git diff --name-only f6c1473 HEAD -- artifacts`), and 45 of them hold a Windows user folder path (`git grep -l -i -E 'C:(\\\\|\\|/)Users' HEAD -- artifacts`). No component, workflow, hook, or test reads one of its files: the root tests write to `tmp_path`, and `tests/unit/test_training.py:804-806` reads the line `/artifacts/training/` of `.gitignore`. Offline tools of `pipeline/` read files of it when a person runs them (`pipeline/evaluation/ml_provenance_audit.py:74`, `pipeline/configs/comparison.json:16-17`) and write their new runs there (`pipeline/evaluation/run_evaluation.py:49`).
- `docs/ARCHITECTURE.md` lists 4 team members with their student numbers, and only it uses `docs/images/image1.png` and `docs/images/image2.png`. `docs/AI_PIPELINE_METRIC_IMPROVEMENTS.md` states a Macro-F1 of 0.9736 that does not measure the model ([ADR-0028, A number in a kept document](0028-repository-layout-for-the-pull-request-into-main.md#a-number-in-a-kept-document)). `docs/data-quality.md`, the data quality step of `main`, and `docs/CHỦ ĐỀ 1.md`, the course brief for Groups 2 and 5, are in Vietnamese; the brief has no final newline, and its name is not kebab-case ([documentation handbook, Files and formatting](../README.md#files-and-formatting)). ADR-0028 keeps these 6 files and `artifacts/` byte for byte at their paths ([Kept parts of `main`](0028-repository-layout-for-the-pull-request-into-main.md#kept-parts-of-main), statement 1; [Documents](0028-repository-layout-for-the-pull-request-into-main.md#documents)).
- Records name files of `artifacts/`: the run record `ml/runs/distilbert_cv/` at `19ece5d`, the frozen manifest `data/benchmarks/final_acceptance_supplement/manifest.json:12`, accepted ADRs, and the kept documents of `main`. The Approved [documentation pruning design](../design/documentation-pruning.md) of `main` lists as non-goals the deletion of `docs/AI_PIPELINE_METRIC_IMPROVEMENTS.md` (NG-02) and the deletion or change of `docs/CHỦ ĐỀ 1.md` (NG-01), and treats `docs/ARCHITECTURE.md` as a living document (lines 70, 95, and 194). The project lead decided this cleanup on 2026-11-29.

## Decision drivers

1. Safety and correctness: no personal data of team members and no number that does not measure the model stay in the tree.
2. Traceability: every removed file stays readable under one named tag, so every record that names it still resolves.
3. Clarity: the tree holds what the system uses, so a new member or a presentation reads the system as it is.

## Considered options

1. Remove `artifacts/` and two documents, keep them under a tag, and move the other two documents: good, because drivers 1 to 3 hold; bad, because the offline tools of `pipeline/` lose their default inputs in the tree.
2. Keep ADR-0028 as it is: good, because no path changes; bad, because every clone keeps 70 MB that nothing reads, the student numbers, and the wrong number.
3. Keep only the files of `artifacts/` that a record names: good, because those records resolve in the tree; bad, because it needs a hand-made list that nothing checks, and most of the folder still stays.

## Decision

We will use option 1.

1. Before any deletion, the project lead sets the annotated tag `archive/artifacts-of-main` on `990345a` and pushes it to the organization repository. Every file that this ADR removes or moves stays readable there: `git show archive/artifacts-of-main:<path>`.
2. `artifacts/` leaves the tree. `.gitignore` ignores `/artifacts/`, so the runs that `pipeline/` writes there stay out of git, and it keeps the line `/artifacts/training/`, which `tests/unit/test_training.py:804-806` checks.
3. `docs/ARCHITECTURE.md`, `docs/images/image1.png`, `docs/images/image2.png`, and `docs/AI_PIPELINE_METRIC_IMPROVEMENTS.md` leave the tree. This overrides NG-02 of the documentation pruning design and its use of `docs/ARCHITECTURE.md` as a living document (lines 70, 95, and 194); the design stays unchanged as a record. NG-01 still holds, because the course brief moves with every byte (statement 4).
4. `docs/data-quality.md` moves to `ml/data-quality.md`, and `docs/CHỦ ĐỀ 1.md` moves to `docs/product/course-topic-1.md`. Both keep their bytes, except line 5 of `data-quality.md`, whose link to the course brief changes to its new path, a broken-link fix. They stay kept documents of `main`, in Vietnamese, outside the hooks that could change or refuse them.
5. The pattern `outside-kept-parts` of `.pre-commit-config.yaml` drops `artifacts` and the four removed files, and names the two moved files at their new paths. `.gitattributes` drops `artifacts/** -text`. No other hook and not the top-level `exclude` change.
6. No record is edited: `ml/runs/`, `data/`, the accepted ADRs, and the kept documents of `main` name the files as they were, and the files are at the tag. The documents of this repository that describe `artifacts/` as a folder of the tree change in the same PR: `README.md`, `ml/README.md`, the [repository checks](../guides/repository-checks.md), and the Draft designs that keep runs or reports there.

```mermaid
flowchart TD
    T["Project lead: tag archive/artifacts-of-main<br/>on 990345a and push it"] --> C{"The tag on GitHub<br/>names 990345a?"}
    C -.->|"no"| STOP["Stop: nothing is deleted"]
    C -->|"yes"| N["Project lead: tells the members whose<br/>runs and documents leave the tree"]
    N --> R["Project lead: git rm and git mv"]
    R --> E["Agent: .gitignore, .gitattributes, hook pattern,<br/>README.md, ml/README.md, guides, designs"]
    E --> K{"pre-commit checks pass,<br/>no kept file changed?"}
    K -.->|"no"| E
    K -->|"yes"| PR["PR into main"]
```

| Passage replaced | Replaced by |
|---|---|
| ADR-0028, [Overview](0028-repository-layout-for-the-pull-request-into-main.md#overview): the node `ART` | Statement 2 |
| ADR-0028, [Kept parts of `main`](0028-repository-layout-for-the-pull-request-into-main.md#kept-parts-of-main), statement 1: "`artifacts/`" and "the 9 documents of Documents" | Statements 2 to 4: 5 documents stay kept, 2 of them at new paths |
| ADR-0028, [Documents](0028-repository-layout-for-the-pull-request-into-main.md#documents), statements 1 and 4, and the last sentence of statement 5 | Statements 3 and 4 |
| ADR-0028, [Copies deleted](0028-repository-layout-for-the-pull-request-into-main.md#copies-deleted-from-buildjoin-main), statement 5: the copy of `artifacts/training/distilbert_cv/fold_metrics.csv` | `ml/runs/distilbert_cv/fold_metrics.csv` stays; its source is at the tag |
| ADR-0028, [Checks](0028-repository-layout-for-the-pull-request-into-main.md#checks), statement 1: "`artifacts/`" and "the 9 kept documents"; statement 5: `artifacts/**` | Statement 5 |
| ADR-0031, [What is retired](0031-retiring-apps-and-the-evaluation-runners-of-main.md#what-is-retired), statement 4, and [Checks and CI](0031-retiring-apps-and-the-evaluation-runners-of-main.md#checks-and-ci), statement 3: "`artifacts/`" and "the 9 kept documents" | Statements 2 to 5 |
| ADR-0031, [Validation](0031-retiring-apps-and-the-evaluation-runners-of-main.md#validation), item 2: "`artifacts/`" | [Validation](#validation) |
| ADR-0032, [Decision](0032-deleting-the-intent-policy-file-of-main.md#decision), statement 5, and ADR-0033, [Decision](0033-deleting-the-scripts-folder-of-main.md#decision), statement 4: the files of `artifacts/` among the records that do not change | Statements 1 and 6 |

The rest of these ADRs still holds.

## Consequences

- Good: a clone has 1,136 files and 70 MB less, and the tree holds no list of team members, no Windows user folder path of `artifacts/`, and no 0.9736.
- Bad: a person who runs an offline tool of `pipeline/` first extracts its inputs from the tag with `git archive archive/artifacts-of-main artifacts | tar -x`, which `.gitignore` then ignores. The personal data stays in the history and at the tag, and records name paths that are only there.
- Follow-ups: before the deletion, the project lead tells the members whose runs and documents leave the tree, the member who works on the evaluation among them, because `artifacts/evaluation/` holds 851 files of the evaluation runs of `main`, and the owner of the documentation pruning design (statement 3). The documents of statement 6 change in the same PR.

## Validation

- The tag `archive/artifacts-of-main` on GitHub names `990345a`, `git ls-tree -r --name-only archive/artifacts-of-main -- artifacts | wc -l` prints 1136, and `git ls-tree -r --name-only HEAD -- artifacts docs/ARCHITECTURE.md docs/images docs/AI_PIPELINE_METRIC_IMPROVEMENTS.md` prints nothing.
- `git diff archive/artifacts-of-main:"docs/CHỦ ĐỀ 1.md" HEAD:docs/product/course-topic-1.md` prints nothing, the same command for `data-quality.md` shows only line 5, and `pre-commit run --all-files --hook-stage manual` passes in CI without changing a kept file.
- Revisit when a file of `artifacts/` is needed in the tree again, or when the tools of `pipeline/` write their runs to `ml/runs/` ([DATA-30](../rules/data-and-ml.md#experiments-and-reproducibility)).
