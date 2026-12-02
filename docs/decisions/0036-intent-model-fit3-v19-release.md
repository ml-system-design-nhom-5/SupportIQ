# ADR-0036: Serving intent model `fit3-v19` in a new release

- **Status:** Accepted
- **Date:** 2026-12-01
- **Deciders:** Project lead
- **Related:** [Requirements](../product/requirements.md) (FR-01, FR-05, FR-06, NFR-01, NFR-02, NFR-05), [ADR-0005](0005-intent-independent-retrieval.md), [ADR-0018](0018-hosting-of-ai-service-on-modal.md), [ADR-0021](0021-repository-layout-and-ai-ml-migration.md), [ADR-0025](0025-routing-configuration-of-the-first-release.md), [ADR-0026](0026-frozen-intent-scenario-set.md), [ADR-0027](0027-retrieval-index-configuration-of-the-first-release.md), [ADR-0030](0030-release-archives-and-the-modal-function-of-ai-service.md), [gate design for a release with KB documents](../design/gate-for-a-release-with-kb-documents.md), [intent evaluation protocol](../design/intent-evaluation-protocol.md), [data and ML rules](../rules/data-and-ml.md) (DATA-20, DATA-23, DATA-30, DATA-35, DATA-55 to DATA-59), [workflow rules](../rules/workflow.md) (WF-01, WF-22 to WF-24), issues [#15](https://github.com/ml-system-design-nhom-5/SupportIQ/issues/15), [#32](https://github.com/ml-system-design-nhom-5/SupportIQ/issues/32), [#34](https://github.com/ml-system-design-nhom-5/SupportIQ/issues/34), [#38](https://github.com/ml-system-design-nhom-5/SupportIQ/issues/38), and [#49](https://github.com/ml-system-design-nhom-5/SupportIQ/issues/49)

## Context

The release in use, `release-2026-11-23-01` ([pinned file](../../eval/releases/pinned-release.txt)), serves the DistilBERT intent classifier `v1.0.0` ([`ml/runs/distilbert_cv/`](../../ml/runs/distilbert_cv/README.md)) together with KB `v2.1` (14 document versions), mapping `v2.1`, prompts `grounded-v4`, routing configuration `main-untuned-v1`, and index `bge-small-en-v1.5-main-untuned-v1-kb-v2.1` ([published manifest](../../eval/releases/release-2026-11-23-01/release-manifest.json)). On `main`, the autoeval measured `v1.0.0` at Macro-F1 0.611 and expected calibration error (ECE) 0.106 on 156 written cases ([ADR-0021, Evaluation evidence on `main`](0021-repository-layout-and-ai-ml-migration.md#evaluation-evidence-on-main)).

On 2026-11-28, the ML team published a new experimental DistilBERT checkpoint as the GitHub Pre-release `fit3-v19` ("SupportIQ Fit3 v19"), with one asset, `fit3-v19.zip` (SHA-256 `51cfa21feecfcf040096b140d3bc2d158433e80c907e93153732fada3ea8dad7`). Every fact below was checked on 2026-12-01 against the downloaded archive and the repository on `main`.

### What `fit3-v19.zip` holds

| File | Size (bytes) | SHA-256 | Notes |
|---|---|---|---|
| `config.json` | 3 349 | `6fa1fa9cc6a94063a977b0adaf2c9c3b296cf296d4ad9dcc6f2c52ca3bac9cb2` | Byte-identical to `v1.0.0`: `DistilBertForSequenceClassification`, 46-label `id2label` bijection |
| `model.safetensors` | 267 967 920 | `4a54dbefe5151e48cdc097db548a6c5b26cf01d1d0f6f43f076f913b091f2906` | Fine-tuned top two transformer layers and head from `fit3-v14` (68 frozen tensors, 36 trainable) |
| `tokenizer.json` | 711 659 | `41b9d12a4c559e4098f30173bc0f76d092c43d7b1f873e7027da45a256f30f87` | WordPiece tokenizer |
| `tokenizer_config.json` | 562 | `15c067a68c4f12b2019e3a892c1158d4735544703fa496f2a6b73242b5812d84` | `BertTokenizer`, `do_lower_case: true`, `max_length: 64`, `model_max_length: 512` |
| `calibration_manifest.json` | 3 036 | `5c3e172b9dec1569c18744c42115667c178db93835c12bee03b61ff04112b170` | `temperature: 1.0`, `method: "fit2_temperature_preserved"`, `calibrated: true` (`calibration_sample_count: 586`), `selective_rejector.enabled: false` |
| `fit3_manifest.json` | 42 370 | `8e75846556312d5b12309e7bad72ba6c2a1127db80d7ca0772b393ecfd7ad1eb` | Provenance (`schema_version: supportiq_fit3_provenance.v2`), seed `20261113`, split cache SHA-256 `583b0c8f122067a84536a71811b7df49537eece7f21c5829d10558f9cb058c9a`, internal leakage audit (0 overlap across split pairs), and dev/calibration metrics |

- **Serving compatibility:** `fit3-v19` uses the same architecture, 46 labels, and tokenization (`max_length: 64`, `padding: "max_length"`, `truncation: true`) as `v1.0.0`. Its calibration temperature is `1.0` and its selective rejector is disabled, so raw softmax in [`distilbert_model.py`](../../ai-service/app/intent/adapters/distilbert_model.py) computes the same probabilities as temperature-scaled softmax with `T = 1.0`.
- **Measured metrics in `fit3_manifest.json` and the pre-release notes:** `bit_dev` (2 748 rows) accuracy 0.99818, Macro-F1 0.998192, ECE 0.013648; `dom_dev` (164 rows) accuracy 0.902439, ECE 0.046023; `dom_dev_noisy` (164 rows) accuracy 0.884146, ECE 0.050141; `cal_dom` (182 rows) accuracy 0.807692, ECE 0.082504; `cal_bitext` (404 rows) accuracy 1.0, ECE 0.012524; `comb_dom_ece` 0.05501; `total_unsafe` 0 across `dev` and `cal` slices (compared to 15 for `fit2`). The GitHub Pre-release notes also report offline benchmark 46-label Macro-F1 0.8196, 73/88 correct-intent drafts, and 9/12 final acceptance.

### Constraints and gaps on `main`

1. **Release archive vs raw model archive ([ADR-0030](0030-release-archives-and-the-modal-function-of-ai-service.md)):** `fit3-v19.zip` holds only the model files, like `v2.0.0-model`. `ai-service` serves only a verified six-asset release packed by `supportiq-release pack-release` into `<release_id>.tar.gz` and named in [`eval/releases/pinned-release.txt`](../../eval/releases/pinned-release.txt).
2. **Model artifact format ([DATA-35](../rules/data-and-ml.md#models-and-artifacts)):** `fit3-v19.zip` has no `artifact.json`. [`model_artifact.py`](../../ai-service/app/intent/adapters/model_artifact.py) requires `artifact.json` in `supportiq-model-artifact/interim-1` with `"calibration": null` and refuses unlisted files in the release folder.
3. **Routing model coupling ([DATA-56, DATA-58](../rules/data-and-ml.md#models-and-artifacts)):** [`manifest_file.py`](../../ai-service/app/release/adapters/manifest_file.py) and [`routing_file.py`](../../ai-service/app/suggestions/adapters/routing_file.py) refuse startup when `assets.routing.model_version` does not equal `assets.model.version`. [`main-untuned-v1`](../../ai-service/routing/main-untuned-v1/routing.json) is bound to `v1.0.0`, and [ADR-0025, Exception to DATA-58](0025-routing-configuration-of-the-first-release.md#exception-to-data-58) covers `main-untuned-v1` only.
4. **Frozen escalation cases ([DATA-23, DATA-57](../rules/data-and-ml.md#splits-and-evaluation-protocol)):** [`data/benchmarks/escalation/interim-v2/`](../../data/benchmarks/escalation/interim-v2/README.md) is frozen for `model_version: "v1.0.0"` and `routing_version: "main-untuned-v1"`, and `supportiq-release run-gate` refuses a candidate whose `model_version` or `routing_version` differs from `written_for`.
5. **Evaluation protocol and missing NFR-01 evidence ([DATA-20, DATA-57](../rules/data-and-ml.md#splits-and-evaluation-protocol)):** The [gate design for a release with KB documents](../design/gate-for-a-release-with-kb-documents.md#data-57-item-2-against-release-2026-11-18-02) applies only when `model`, `prompts`, and `routing` keep the SHA-256 digests of `release-2026-11-18-02`. The [intent evaluation protocol](../design/intent-evaluation-protocol.md) is still Draft, [ADR-0026](0026-frozen-intent-scenario-set.md) is still Proposed, the shared scenario set does not exist (CST-02), and `fit3-v19` has no 10-fold cross-validation run on Bitext (NFR-01). In addition, `ai-service` does not yet normalize numbered placeholders before classification ([DATA-59](../rules/data-and-ml.md#models-and-artifacts), [#49](https://github.com/ml-system-design-nhom-5/SupportIQ/issues/49)).

## Decision drivers

1. **Correctness and safety:** every guardrail of TEST-26 and every mandatory escalation case of the offline evaluation gate must pass on the exact candidate before publication; no safety threshold is weakened, and missing evidence is reported honestly (DATA-48, DATA-57, NFR-05).
2. **Traceability and human control:** the new model has an immutable run record in `ml/runs/fit3-v19/`, an immutable routing configuration version, a newly frozen and approved escalation case set, and a full release archive verified against its manifest in git (DATA-30, DATA-36, DATA-56, ARCH-40).
3. **Reliability and latency:** `fit3-v19` keeps the DistilBERT architecture, weight size (268 MB), and `max_length` (64), so CPU memory and latency on Modal stay within the envelope of `release-2026-11-23-01` (NFR-08).
4. **Low blast radius and reversibility:** keeping `ai-service` runtime code, `backend`, `frontend`, and `contracts` unchanged minimizes risk and allows an instant rollback to `release-2026-11-23-01` by reverting `eval/releases/pinned-release.txt` and redeploying its existing archive (ADR-0030).

## Considered options

1. **Serve `fit3-v19` in a new release archive (`release-2026-12-01-01`) with no `ai-service` code changes**, paired with a new untuned routing configuration `main-untuned-v2` (extending ADR-0025's temporary exception until `#15` closes) and a new frozen escalation case set `escalation/interim-v3`, keeping GitHub Pre-release `fit3-v19` as the raw model archive.
2. **Modify `ai-service` first** to accept non-null `calibration` in `model_artifact.py` and apply placeholder normalization (DATA-59, `#49`), then package and release `fit3-v19`.
3. **Defer releasing `fit3-v19`** until routing thresholds are tuned on validation data (`#15`), the DATA-20 evaluation protocol is approved, and a 10-fold cross-validation run on Bitext is recorded (do nothing; stay on `release-2026-11-23-01` / `v1.0.0`).

## Decision

We adopt option 1. The statements below are normative.

```mermaid
flowchart TD
    RAW["GitHub Pre-release fit3-v19<br/>(fit3-v19.zip, immutable raw model archive)"] -->|"verified SHA-256"| RUN["ml/runs/fit3-v19/<br/>run.json, model-artifact.json, README.md"]
    RUN -->|"model asset (5 files)"| CAND["Candidate release<br/>release-2026-12-01-01"]
    RT["ai-service/routing/main-untuned-v2/<br/>routing.json (model_version: fit3-v19)"] -->|"routing asset"| CAND
    PREV["Unchanged assets from release-2026-11-23-01:<br/>KB v2.1, mapping v2.1, grounded-v4, BGE index"] -->|"4 unchanged assets"| CAND
    CASES["data/benchmarks/escalation/interim-v3/<br/>41 frozen cases + project lead approval.json"] -->|"mandatory escalation cases"| GATE{"Offline evaluation gate<br/>in Docker (run-gate.sh)"}
    CAND --> GATE
    GATE -->|"passes: 41/41 cases, 3 checks,<br/>backend & ai-service guardrails"| PUB["publish-candidate & pack-release --pin<br/>release-2026-12-01-01.tar.gz"]
    GATE -.->|"fails: gate-run.json recorded,<br/>ID retired (ARCH-40)"| STAY["release-2026-11-23-01 stays in service"]
    PUB -->|"upload archive to GitHub Release<br/>tag release-2026-12-01-01"| CHK{"download-release &<br/>check-pinned-release --remote"}
    CHK -->|"passes"| PIN["Commit pinned-release.txt &<br/>modal deploy ai-service/modal_app.py"]
    CHK -.->|"fails: archive mismatch or missing"| STAY
```

### Model asset and run record

1. GitHub Pre-release `fit3-v19` (`fit3-v19.zip`, SHA-256 `51cfa21feecfcf040096b140d3bc2d158433e80c907e93153732fada3ea8dad7`) stays unchanged as the immutable raw model archive, matching the role of `v1.0.0-model` and `v2.0.0-model` for `v1.0.0`.
2. We will add the run record [`ml/runs/fit3-v19/`](../../ml/runs/) with `run.json`, `model-artifact.json`, and `README.md`, populated exclusively from the verified `fit3-v19.zip` (`fit3_manifest.json` and `calibration_manifest.json`). Missing DATA-30 fields (environment lockfile, code commit of the training run, and 10-fold Bitext CV metrics) are listed explicitly under `not_recorded`, as in [`ml/runs/distilbert_cv/run.json`](../../ml/runs/distilbert_cv/run.json).
3. `model-artifact.json` uses `supportiq-model-artifact/interim-1` with `model_version` `"fit3-v19"`, `preprocessing` (`max_length: 64`, `padding: "max_length"`, `truncation: true`), `training_data_manifest_sha256` `"583b0c8f122067a84536a71811b7df49537eece7f21c5829d10558f9cb058c9a"` (`split_manifest_summary.cache_sha256` of `fit3_manifest.json`), `metrics_summary` referencing `run_id` `"fit3-v19"` with measured metrics from `fit3_manifest.json`, and `calibration` `null`. Because `fit3-v19` has `temperature: 1.0` and `selective_rejector.enabled: false`, `ai-service`'s existing softmax computes identical probabilities with no serving code change.
4. The `model` asset of the release folder holds exactly five files: `artifact.json` (copied from `ml/runs/fit3-v19/model-artifact.json`), `config.json`, `model.safetensors`, `tokenizer.json`, and `tokenizer_config.json`. `calibration_manifest.json` and `fit3_manifest.json` remain in the raw archive `fit3-v19.zip` and summarized in `ml/runs/fit3-v19/run.json`, just as `training_report.json` and `train_sample_ids.json` remain in `distilbert-supportiq.zip`.

### Routing configuration and extension of ADR-0025

1. We will add a new routing configuration source `ai-service/routing/main-untuned-v2/routing.json` in `supportiq-routing-configuration/interim-1`, with `version` `"main-untuned-v2"`, `model_version` `"fit3-v19"`, and the exact same thresholds (`min_top_probability: 0.70`, `min_top_two_gap: 0.10`, `rerank_weight: 0.15`, `high_band_min_probability: 0.90`, `sensitive_intents: ["cancel_order", "request_refund", "return_product", "payment_issue"]`, `sensitive_intent_min_probability: 0.10`) and 53 sensitive terms as [`main-untuned-v1`](../../ai-service/routing/main-untuned-v1/routing.json).
2. `ai-service/routing/main-untuned-v1/routing.json` stays untouched so earlier releases remain reproducible.
3. [`ai-service/tests/unit/suggestions/test_routing_sources.py`](../../ai-service/tests/unit/suggestions/test_routing_sources.py) checks both `main-untuned-v1` (for `v1.0.0`) and `main-untuned-v2` (for `fit3-v19`).
4. **Temporary exception to DATA-58 and ADR-0005:** This ADR extends [ADR-0025, Exception to DATA-58](0025-routing-configuration-of-the-first-release.md#exception-to-data-58), statement 1, from `main-untuned-v1` only to `main-untuned-v1` and `main-untuned-v2`. For `main-untuned-v2`, `τ`, `δ`, and `λ` remain untuned values from `main`, and the project lead's approval of this ADR stands in for the policy owner and RAG engineer review of the unchanged 53 sensitive terms. Removal condition (WF-24): the exception ends when issue [#15](https://github.com/ml-system-design-nhom-5/SupportIQ/issues/15) publishes a validation-tuned routing configuration that passes the offline evaluation gate.

### Offline evaluation gate and `escalation/interim-v3`

1. We will add a new escalation case set `data/benchmarks/escalation/interim-v3/` (`cases.json`, `approval.json`, `README.md`) while keeping `interim-v1` and `interim-v2` byte-for-byte unchanged (DATA-23). `interim-v3/cases.json` preserves all 41 cases, messages, `as_of` timestamps, injected distributions, and expected outcomes of `interim-v2` unchanged, updating only `set` to `"escalation/interim-v3"`, `written_for.model_version` to `"fit3-v19"`, and `written_for.routing_version` to `"main-untuned-v2"`.
2. The project lead approves and freezes `interim-v3/approval.json` before `run-gate.sh` runs. After approval, `interim-v3/cases.json` is never edited (DATA-23, guardrail 5).
3. The candidate passes DATA-57 item 1 only when `eval/release/gate/run-gate.sh` exits 0 in Docker on a clean committed worktree: all 41 cases (including the 6 `real_model` cases evaluated by `fit3-v19`), all 3 candidate checks, and both guardrail suites (`ai_service_guardrails` and `backend_guardrails`) pass with zero failures, zero errors, and zero skips.
4. **Temporary exception to DATA-57 item 2 and DATA-20:** Because the [intent evaluation protocol](../design/intent-evaluation-protocol.md) is Draft, [ADR-0026](0026-frozen-intent-scenario-set.md) is Proposed, and no 10-fold Bitext cross-validation run exists for `fit3-v19`, this release accepts the offline evidence recorded in `fit3_manifest.json` (`total_unsafe: 0`, `bit_dev` accuracy 0.99818, `dom_dev` accuracy 0.902439, `cal_dom` ECE 0.082504) and the `fit3-v19` pre-release notes (46-label Macro-F1 0.8196 vs `v1.0.0`'s 0.611 on `main`'s autoeval) as sufficient to proceed to the gate, while explicitly recording the missing 10-fold CV (NFR-01) and unapproved DATA-20 protocol as known limits. Removal condition (WF-24): ends when the DATA-20 protocol is approved and [#32](https://github.com/ml-system-design-nhom-5/SupportIQ/issues/32) / [#34](https://github.com/ml-system-design-nhom-5/SupportIQ/issues/34) run comparative intent evaluation in the gate.

### Release assets and publish order

1. `kb` (`v2.1`), `mapping` (`v2.1`), `prompts` (`grounded-v4`), and `index` (`bge-small-en-v1.5-main-untuned-v1-kb-v2.1`, including the BGE encoder files) keep the exact versions, paths, and SHA-256 digests of `release-2026-11-23-01`.
2. The candidate release uses a new unused `release_id` starting with `release-2026-12-01-01` (if a gate run fails, that ID is retired and the next sequential ID is used; ARCH-40).
3. Publication follows the exact order of [ADR-0030, Release archives](0030-release-archives-and-the-modal-function-of-ai-service.md#release-archives) and [`eval/release/README.md`, Publish](../../eval/release/README.md#publish): commit implementation → `build-candidate` → `run-gate.sh` → `publish-candidate` → commit `eval/releases/<release_id>/{gate-run.json,release-manifest.json}` → `pack-release --pin` → upload `<release_id>.tar.gz` to GitHub Release tagged `<release_id>` → `download-release --release <release_id> --yes` → `check-pinned-release --remote` → commit `eval/releases/pinned-release.txt` → deploy to Modal with `modal deploy ai-service/modal_app.py`.

### Passages of other ADRs that this ADR replaces

| ADR and passage | Replaced by |
|---|---|
| [ADR-0025, Exception to DATA-58](0025-routing-configuration-of-the-first-release.md#exception-to-data-58), statement 1 ("for the routing configuration `main-untuned-v1` only") | [Routing configuration and extension of ADR-0025](#routing-configuration-and-extension-of-adr-0025), statement 4: applies to `main-untuned-v1` and `main-untuned-v2` until `#15` closes |

The rest of ADR-0025, ADR-0027, and ADR-0030 still holds.

## Consequences

### Positive

- `ai-service` serves the improved `fit3-v19` classifier through the verified release pipeline without altering `ai-service` runtime code, `backend`, `frontend`, or `contracts`.
- Every checksum of `fit3-v19` is verified end to end from `ml/runs/fit3-v19/` through `release-manifest.json`, `<release_id>.tar.gz`, `download-release`, and `ai-service serve`.
- All 6 `real_model` escalation cases and all 35 other cases of `interim-v3`, plus all 77 guardrail tests, run against `fit3-v19` in Docker before anything is published.
- Rollback to `v1.0.0` (`release-2026-11-23-01`) remains a single revert of `eval/releases/pinned-release.txt` and one `modal deploy`, because `release-2026-11-23-01.tar.gz` remains on GitHub Releases.

### Negative

- `τ`, `δ`, and `λ` in `main-untuned-v2` are still untuned values from `main`, not tuned on validation data for `fit3-v19` (`#15`).
- `ai-service` still does not normalize numbered placeholders (`[ORDER_ID_1]` to `[ORDER_ID]`) before classification (DATA-59, `#49`), and `artifact.json` keeps `"calibration": null` even though `fit3-v19` was verified at `T = 1.0`.
- `fit3-v19` lacks a 10-fold Bitext cross-validation run record (NFR-01) and was not yet compared on an approved DATA-20 frozen scenario set (`ADR-0026` remains Proposed).
- All 14 versions of KB `v2.1` still expire on `2026-12-31T23:59:59Z`.

### Follow-ups

- Tune `τ`, `δ`, and `λ` on validation data for `fit3-v19` and end the `ADR-0025` / `ADR-0036` routing exception ([#15](https://github.com/ml-system-design-nhom-5/SupportIQ/issues/15)).
- Add placeholder normalization before classification and search in `ai-service` ([#49](https://github.com/ml-system-design-nhom-5/SupportIQ/issues/49)), and extend the model artifact format to carry calibration metadata when a model with `T != 1.0` arrives.
- Approve the DATA-20 evaluation protocol and record the comparative evaluation of `fit3-v19` against the baseline and `v1.0.0` ([#32](https://github.com/ml-system-design-nhom-5/SupportIQ/issues/32), [#34](https://github.com/ml-system-design-nhom-5/SupportIQ/issues/34)).
- Record the post-deploy Modal cold start, latency, and end-to-end verification of the new release in [`deploy/README.md`](../../deploy/README.md).

## Pros and cons of the options

### Option 1: Release `fit3-v19` with no `ai-service` code change, `main-untuned-v2`, and `interim-v3`

- Good, because `fit3-v19` uses `T = 1.0` and the exact DistilBERT interface `ai-service` already serves, keeping the diff small, safe, and easy to roll back.
- Good, because all release integrity, routing version coupling, and offline gate checks run unmodified.
- Bad, because it extends ADR-0025's untuned routing exception to `main-untuned-v2` and leaves DATA-59 placeholder normalization and non-null calibration metadata to follow-up work.

### Option 2: Modify `ai-service` for calibration and DATA-59 before releasing `fit3-v19`

- Good, because `artifact.json` would record `temperature: 1.0` directly and `#49` would close in the same release.
- Bad, because changing `ai-service` serving code, artifact schemas, and tests enlarges review scope (WF-11), mixes a code change with a model swap, and provides no numerical change for `T = 1.0`.

### Option 3: Defer releasing `fit3-v19` until `#15`, DATA-20, and 10-fold CV finish

- Good, because no temporary exception to DATA-58 or DATA-57 item 2 is needed.
- Bad, because the demo continues serving `v1.0.0` (autoeval Macro-F1 0.611) while a verified `fit3-v19` checkpoint with higher offline accuracy and zero unsafe drafts on its dev/cal slices sits unused.

## Validation

- `ml/runs/fit3-v19/model-artifact.json` and `ai-service/routing/main-untuned-v2/routing.json` pass `ai-service` unit tests (`uv run pytest`, `ruff`, `pyright`, `lint-imports`).
- `supportiq-release build-candidate` builds the candidate release and passes `verify_candidate`.
- `eval/release/gate/run-gate.sh` exits 0 in Docker on the committed worktree with `data/benchmarks/escalation/interim-v3/cases.json`: 41/41 cases pass (including all 6 `real_model` cases on `fit3-v19`), all 3 candidate checks pass, and both guardrail suites pass with 0 failures, 0 errors, and 0 skips.
- `publish-candidate`, `pack-release --pin`, GitHub Release upload, `download-release --release <release_id> --yes`, and `check-pinned-release --remote` all exit 0 with matching checksums and archive size.
- After `modal deploy ai-service/modal_app.py`, `GET /health/ready` returns `204`, `GET /v1/asset-versions` reports the new `release_id`, `model_version: "fit3-v19"`, and `routing_version: "main-untuned-v2"`, and `deploy/README.md` records the run.
- Revisit when `#15` tunes routing thresholds on validation data, when a model with `temperature != 1.0` arrives, when `#49` lands placeholder normalization in `ai-service`, or when the shared scenario set arrives.

## Open questions

None.
