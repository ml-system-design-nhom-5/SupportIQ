# Run `fit3-v19`: the intent model `fit3-v19`

The run record for the DistilBERT intent classifier `fit3-v19`, published as the GitHub Pre-release `fit3-v19` (`fit3-v19.zip`, SHA-256 `51cfa21feecfcf040096b140d3bc2d158433e80c907e93153732fada3ea8dad7`) and selected for serving in [ADR-0036](../../../docs/decisions/0036-intent-model-fit3-v19-release.md) ([DATA-30](../../../docs/rules/data-and-ml.md#experiments-and-reproducibility)). Every value below comes from `fit3_manifest.json`, `calibration_manifest.json`, and the `fit3-v19` GitHub Pre-release notes; no value comes from a new training run.

## Run ID

`fit3-v19` matches `model_version` in `fit3_manifest.json` and `calibration_manifest.json` and fits the run ID pattern of [`ai-service/README.md`, Asset formats](../../../ai-service/README.md#asset-formats).

## Files

| File | Holds |
|---|---|
| [`run.json`](run.json) | The source command, configuration, calibration metadata, split counts and digests, recorded metrics, fields not recorded, and asset checksums |
| [`model-artifact.json`](model-artifact.json) | The `artifact.json` of the model asset in `supportiq-model-artifact/interim-1` (`calibration: null`, SHA-256 `7805f0dd2fbfa4f6b97739a973987bda0afbdf7392ff7967e667d0d3ae70ce29`), copied into the `model` folder of a release |

`calibration_manifest.json` and `fit3_manifest.json` stay in the GitHub Pre-release archive `fit3-v19.zip` ([ADR-0018, Artifact store](../../../docs/decisions/0018-hosting-of-ai-service-on-modal.md#artifact-store)), and `run.json` records their values and checksums.

## Sources

| Value | Source |
|---|---|
| Weights, tokenizer, and `config.json` checksums | `fit3-v19.zip` from GitHub Pre-release `fit3-v19`, verified against SHA-256 `51cfa21feecfcf040096b140d3bc2d158433e80c907e93153732fada3ea8dad7` on 2026-12-01 |
| Configuration, split cache digest (`583b0c8f...`), `created_at`, internal leakage audit, and dev/cal slice metrics | `fit3_manifest.json` (`supportiq_fit3_provenance.v2`, SHA-256 `8e75846556312d5b12309e7bad72ba6c2a1127db80d7ca0772b393ecfd7ad1eb`) inside `fit3-v19.zip` |
| Tokenization (`max_length` 64, `padding` `max_length`, `truncation` `true`), temperature `1.0`, and disabled selective rejector | `calibration_manifest.json` (`selective_calibration.v1`, SHA-256 `5c3e172b9dec1569c18744c42115667c178db93835c12bee03b61ff04112b170`) inside `fit3-v19.zip` |
| `release_notes_offline_benchmark` (`macro_f1_46` 0.8196, `73/88` correct-intent drafts, `9/12` final acceptance) | GitHub Pre-release `fit3-v19` notes |

## Checks

- `config.json` (3 349 bytes, SHA-256 `6fa1fa9cc6a94063a977b0adaf2c9c3b296cf296d4ad9dcc6f2c52ca3bac9cb2`) is byte-identical to `v1.0.0` and maps outputs `0` to `45` bijectively to the 46 labels of `contracts/schemas/IntentLabel.yaml` in alphabetical order.
- `calibration_manifest.json` and `fit3_manifest.json` agree on every artifact SHA-256 (`model.safetensors`, `tokenizer.json`, `config.json`) and on `temperature: 1.0`, `selective_rejector.enabled: false`.
- Because `temperature` is `1.0` and the selective rejector is disabled, raw softmax in `ai-service` produces the same probabilities as temperature-scaled softmax with `T = 1.0` ([ADR-0036, Model asset and run record](../../../docs/decisions/0036-intent-model-fit3-v19-release.md#model-asset-and-run-record)).

## Known limits

- The run did not record the training git commit, an environment lockfile, or a 10-fold cross-validation run on Bitext (`NFR-01`), listed under `not_recorded` in `run.json` ([ADR-0036, Context](../../../docs/decisions/0036-intent-model-fit3-v19-release.md#constraints-and-gaps-on-main)).
- `model-artifact.json` sets `calibration` to `null` as required by `supportiq-model-artifact/interim-1` (`T = 1.0`), and `ai-service` does not yet normalize numbered placeholders before classification ([DATA-59](../../../docs/rules/data-and-ml.md#models-and-artifacts), [#49](https://github.com/ml-system-design-nhom-5/SupportIQ/issues/49)).
- The training split cache (`cache_sha256` `583b0c8f...`) was produced by the Fit3 training pipeline outside the repository's `data/splits/` manifests and is not committed to git.
