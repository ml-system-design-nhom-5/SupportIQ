# ADR-0042: Remove NFR-09 and NFR-10 from system evaluation

- **Status:** Proposed
- **Date:** 2026-12-04
- **Deciders:** project lead, QA / ML / Platform engineers
- **Related:** [requirements](../product/requirements.md#5-quality-requirements) (NFR-09, NFR-10), [ADR-0016](0016-hosting-on-free-tiers.md#deviations-from-the-requirements), [three-tier NFR evaluation design](../design/three-tier-nfr-evaluation.md), [telemetry export design](../design/telemetry-export-and-dashboards.md), [system-eval README](../../eval/system-eval/README.md)

## Context

- [Requirements §5](../product/requirements.md#5-quality-requirements) defines eleven non-functional requirements (`NFR-01` to `NFR-11`), including `NFR-09` (Traceability and auditability) and `NFR-10` (Cost), and ranks the decision priority order as `correctness and safety -> traceability and human control -> reliability and latency -> cost`.
- [ADR-0016](0016-hosting-on-free-tiers.md#deviations-from-the-requirements) records a free-tier deviation for the AWS budget part of `NFR-10`: infrastructure cost is `0 USD` on free plans while `NFR-10` still measures LLM tokens per suggestion.
- The approved [three-tier NFR evaluation design](../design/three-tier-nfr-evaluation.md#design) defines `supportiq-system-eval` in `eval/system-eval/` as a 12-row System NFR Coverage Matrix (`NFR-01`..`NFR-11` + Safety):
  - `NFR-09` (`Traceability & audit`) aggregates keyword-matched `pytest --junitxml` checks (`audit`, `trace`, `asset_versions`, `admin_versions`, `kb_document_version`, `decision_export`, `decision_record`, `unknown_stored_values`, `privileges`, `triggers_and_constraints`) in [`security_rules.py`](../../eval/system-eval/src/supportiq_system_eval/domain/security_rules.py) together with `guardrails_passed` and `guardrails_total` from `supportiq-release` `gate-run.json`.
  - `NFR-10` (`Cost`) reads `llm_cost_micro_usd` (`total`, `llm_call_count`, `average`) from a `GET /v1/console/reports` JSON export passed via `--console-report`, parsed by `load_console_cost_report` into `ConsoleCostReport`, and evaluated by `_evaluate_nfr10` in [`evaluator.py`](../../eval/system-eval/src/supportiq_system_eval/domain/evaluator.py).
  - In `--live` mode, [`collect_system_eval.sh`](../../eval/system-eval/scripts/collect_system_eval.sh) signs in with manager credentials, exports `GET /v1/console/reports` to `console-report.json`, and passes `--console-report` to `supportiq-system-eval`.
- On 2026-12-04, the requester asked to remove both Traceability & auditability (`NFR-09`) and Cost (`NFR-10`) from whole-system evaluation in the repository codebase. Removing these rows alters the approved [three-tier NFR evaluation design](../design/three-tier-nfr-evaluation.md) and drops system-eval coverage of two quality requirements, so [WF-01](../rules/workflow.md#design-first-gate) requires an accepted ADR before modifying `eval/system-eval/`.

## Decision drivers

1. Correctness and safety: preserve all mandatory safety, oversight, and security guardrails (`FR-04`, `FR-06`, `NFR-05`, `NFR-06`) and avoid miscounting evaluated or missing NFR totals.
2. Traceability and human control: keep insert-only audit logging (`FR-07`), version provenance, and staff controls active in `backend`, `ai-service`, and component `pytest` suites even when `NFR-09` is excluded from `supportiq-system-eval`.
3. Reliability and latency: keep `NFR-07` (`pytest --junitxml`, `Schemathesis`, `gate-run.json`, `k6` error rate) and `NFR-08` (`k6`, `docker stats`) verification unaffected.
4. Cost: reduce maintenance and collection complexity in `eval/system-eval/` by removing `--console-report` intake and live `GET /v1/console/reports` manager sign-in from `collect_system_eval.sh`.

## Considered options

1. Keep the 12-row System NFR Coverage Matrix unchanged (do nothing).
2. Remove `NFR-09` and `NFR-10` from `supportiq-system-eval` (`eval/system-eval/`) and `collect_system_eval.sh`, while retaining runtime audit logging, LLM cost recording, telemetry dashboards, and [requirements §5](../product/requirements.md#5-quality-requirements).
3. Remove `NFR-09` and `NFR-10` from `eval/system-eval/`, remove `NFR-09` and `NFR-10` from [requirements §5](../product/requirements.md#5-quality-requirements), and retire runtime audit/cost tracking.

## Decision

We will apply Option 2: remove the `NFR-09` (`Traceability & audit`) and `NFR-10` (`Cost`) criteria and `NFR-10` `--console-report` intake from `eval/system-eval/`, reducing the System NFR Coverage Matrix from 12 rows (11 individual NFRs + Summary) to 10 rows (9 individual NFRs: `NFR-01`..`NFR-08` and `NFR-11`, plus Summary), while leaving product runtime behavior and component test suites unchanged.

1. Remove `NFR-09` and `NFR-10` evaluation logic (`eval/system-eval/src/supportiq_system_eval/domain/`):
   - Delete `evaluate_nfr09` and `_TRACEABILITY_KEYWORDS` from `security_rules.py`, and remove `evaluate_nfr09(bundle)` and `_evaluate_nfr10(bundle)` from `evaluate_system_nfrs` in `evaluator.py`. `pytest --junitxml` and `gate-run.json` stay active for `FR-04/06 & NFR-05`, `NFR-06`, and `NFR-07`.
   - Update `_build_summary_row` in `evaluator.py` and `StatusSummaryCounts` documentation in `models.py` from 11 NFR totals to 9 NFR totals, and update matrix headings/docstrings in `table_renderer.py`, `runner.py`, and `cli.py` from 12 rows (`NFR-01`..`NFR-11` + Safety) to 10 rows (`NFR-01`..`NFR-08`, `NFR-11` + Safety).
2. Retire `--console-report` and `ConsoleCostReport` (`eval/system-eval/src/supportiq_system_eval/`):
   - Remove `ConsoleCostReport`, `SystemEvaluationBundle.console_report`, `load_console_cost_report`, `--console-report` CLI parsing/loading in `composition_root/cli.py`, and the `ConsoleReport` tool summary row in `table_renderer.py`.
   - Passing `--console-report` to `supportiq-system-eval` fails argument parsing with exit code `2`.
3. Update the system-eval collector and `k6` metadata (`eval/system-eval/scripts/collect_system_eval.sh`, `eval/system-eval/k6/nfr08_load.js`):
   - Remove the manager sign-in and `GET /v1/console/reports` request that writes `console-report.json`, remove `--console-report` forwarding in both `--live` and `--aggregate-only` flows, and remove `NFR-10` text from `collect_system_eval.sh` and `k6/nfr08_load.js` comments while keeping `baseline`, `concurrent`, and `peak50` load scenarios for `NFR-08`.
4. Passages of the approved [three-tier NFR evaluation design](../design/three-tier-nfr-evaluation.md) that this ADR replaces:
   - In [Summary](../design/three-tier-nfr-evaluation.md#summary), item 3: "12-row System NFR Matrix (`NFR-01`..`NFR-11` + Safety)" and `GET /v1/console/reports`.
   - In [Goals](../design/three-tier-nfr-evaluation.md#goals-and-non-goals): `NFR-09` in the third bullet, and the fourth bullet (`NFR-10` Cost).
   - In [Design](../design/three-tier-nfr-evaluation.md#design): the `System Evaluation` row of `Three isolated CLI commands`, "12-row System NFR Matrix" in the table heading, the `NFR-09` row, the `NFR-10` row, and `ConsoleReport` mentions in `Errors and guardrails` and `Testing and evaluation`.
   - The rest of [three-tier NFR evaluation design](../design/three-tier-nfr-evaluation.md) still holds.
5. Runtime audit logging and cost metrics remain intact:
   - `backend`, `ai-service`, `contracts/`, and `docs/product/requirements.md` are not modified by this decision. Insert-only audit logging (`NFR-09`) and `GET /v1/console/reports` LLM cost fields (`NFR-10`) remain active in `backend` and covered by `backend/` `pytest` suites and telemetry views ([telemetry export design](../design/telemetry-export-and-dashboards.md)).

## Consequences

### Positive

- `supportiq-system-eval` reports only the 9 NFR rows requested (`NFR-01`..`NFR-08`, `NFR-11`) plus `Summary`.
- `collect_system_eval.sh --live` no longer signs in with manager credentials or depends on `GET /v1/console/reports`, shrinking CLI flags and domain/adapter code in `eval/system-eval/`.

### Negative

- Whole-system evaluation reports (`supportiq-system-eval` stdout table and JSON output) no longer include automated traceability/auditability (`NFR-09`) or LLM cost (`NFR-10`) verification, even though traceability and human control sit in the second-highest priority tier of [requirements §5](../product/requirements.md#5-quality-requirements).
- Scripts or readers expecting `NFR-09`, `NFR-10`, an 11-NFR `status_counts` total, or `--console-report` break after implementation.

### Follow-ups

- Wait for acceptance of this ADR by the project lead and `QA / ML / Platform engineers` before implementing any code change (`WF-01`, `WF-02`).
- In the implementation PR, update `eval/system-eval/` code, unit tests (`test_system_eval.py`), [`eval/system-eval/README.md`](../../eval/system-eval/README.md), [`eval/system-eval/pyproject.toml`](../../eval/system-eval/pyproject.toml), [`eval/README.md`](../../eval/README.md), [`docs/design/three-tier-nfr-evaluation.md`](../design/three-tier-nfr-evaluation.md), [`docs/design/model-benchmark.md`](../design/model-benchmark.md), and [`README.md`](../../README.md).
- Update the note for ADR-0042 in the [ADR index](README.md) when this ADR is accepted.

## Pros and cons of the options

### Keep the 12-row System NFR Coverage Matrix unchanged

- Good, because all eleven NFRs from [requirements §5](../product/requirements.md#5-quality-requirements) stay visible in one command with zero breaking changes to CLI flags or JSON schema.
- Bad, because it ignores the requester's decision to exclude Traceability & auditability and Cost from whole-system evaluation.

### Remove NFR-09 and NFR-10 from `supportiq-system-eval` only

- Good, because it drops `NFR-09` and `NFR-10` cleanly from the system evaluation tool, matrix, and live collector without weakening `FR-07`, insert-only database guardrails, or `backend` manager reports.
- Bad, because it diverges from `three-tier-nfr-evaluation.md` unless updated and leaves `NFR-09` and `NFR-10` without a row in `supportiq-system-eval`.

### Also remove NFR-09 and NFR-10 from requirements and runtime features

- Good, because requirements and `supportiq-system-eval` would stay one-to-one without leftover unaggregated NFR IDs.
- Bad, because dropping auditability conflicts with `FR-07`, `SEC-39`, and traceability priorities, and requires unnecessary breaking contract and `backend` changes.

## Validation

- Unit tests in `eval/system-eval/tests/unit/test_system_eval.py` pass with `--disable-socket` and zero skipped tests (`TEST-20`), asserting:
  - `nfr_matrix` contains 10 rows (`NFR-01`..`NFR-08`, `NFR-11`, `Summary`) and `status_counts` totals sum to `9`.
  - `NFR-09`, `NFR-10`, and tool row `ConsoleReport` are absent from reports and JSON output.
  - Passing `--console-report` to `supportiq-system-eval` exits with status code `2`.
- Static checks in `eval/system-eval/` (`ruff format --check .`, `ruff check .`, `pyright`, `lint-imports`) pass with zero issues.
- Revisit if project evaluation reviewers require `NFR-09` or `NFR-10` back in whole-system NFR coverage reporting.

## Open questions

- Confirm whether [requirements §5](../product/requirements.md#5-quality-requirements) should keep `NFR-09` and `NFR-10` unchanged (Option 2, verified via `backend` tests and telemetry) or whether a follow-up requirements edit is desired.
- Confirm whether `k6/nfr08_load.js` should keep its existing `baseline` (`1 VU`, 5 draftable calls) and `concurrent` (`5 VUs`, 15 draftable calls) scenarios unchanged purely for `NFR-08` latency/slowdown testing once `NFR-10` cost reporting is removed.
