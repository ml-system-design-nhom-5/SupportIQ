# Design: Window Voting

- **Status:** In review
- **Owner:** ai-service
- **Reviewers:** owners of `ai-service`, `backend`, `frontend`, and the contracts gatekeeper
- **Last reviewed:** 2026-12-03
- **Related:** FR-01, FR-06, [DATA-57, DATA-58, DATA-59](../rules/data-and-ml.md)

## Summary

The intent model reads 64 tokens and learned on short messages, so a request inside a long message is diluted or cut off. Window Voting classifies every window of a message with the unchanged `fit3-v19` and pools the windows by their confidence.

**Revision of 2026-12-03.** The model half of the authority check reads the highest probability of each sensitive intent in any window, instead of its probability in the pooled distribution. Pooling dilutes an unsure window, and a sensitive request that the customer states vaguely is often an unsure window, so the pooled check lost authority flags as messages grew longer (FR-06). The intent, its confidence, τ, δ, and the rerank still read the pooled distribution. The earlier decision is kept under [Alternatives considered](#alternatives-considered).

## Goals and non-goals

### Goals

- One intent distribution for each message, with the same port and the same confidence.
- A message of one window gives exactly the result of truncation from the head (`raw_head`).
- Every token of the message reaches the model, and the message is never edited.

### Non-goals

- Changing the weights, the architecture, the tokenizer, or `max_length` of the model.
- TF-IDF, a linear probe, negation filters, disagreement guards, or several intents.
- Tuning τ, δ, or the sensitive-intent threshold.

## Design

The steps are in the [feature guide](../features/window-voting.md). `DistilBertClassifier` applies them, so the pipeline, the routing, and the offline evaluation gate see no new step.

The values 24, 12, 36, 3 words, and 2 are those of the experiment, which set them on development data before it scored the evaluation sets.

### Authority check

- `IntentDistribution` gets `window_peaks`: the highest probability of each intent in any window of the message. It is empty for a message of one window and for any distribution that was not pooled, such as an injected one of the gate.
- `pool_distributions` fills `window_peaks` from the window distributions. The pooled probabilities do not change.
- `requires_authority` compares, for each sensitive intent, the higher of its pooled probability and its window peak with `sensitive_intent_min_probability`. For a message of one window, the result is exactly the one of head truncation.
- The `IntentClassifier` port, the routing configuration, and its threshold 0.10 do not change. The check still only adds the flag, and a staff choice still replaces the distribution.
- More tickets go to a manager: the window maximum flags 4 to 15 of 200 joined messages that are not sensitive, against 0 to 2 for the pooled check. The team accepted this load on 2026-12-03 (FR-06).

### Data and contracts

No contract, schema, or migration changes. The intent output keeps one intent and its confidence. `window_peaks` stays inside `ai-service` and is never returned.

### Errors and guardrails

- A model output that is not a score for every intent raises `IntentModelError`, for each window.
- The sensitive-term half of the authority check reads the whole message. The model half reads the highest probability in any window, so the number of other sentences cannot hide a sensitive intent (FR-06).

## Evaluation

Measured on 2026-12-02 with the code of `ai-service` and `fit3-v19` (`4a54dbefe515`), on synthetic data only. Transformers 5.24.1 (`ai-service` pins 5.22.1), 2 CPU threads. The windows equal those of the experiment on every message, and the probabilities differ by less than 4e-6.

| Head truncation → Window Voting | ACM-240 | Long-tail set (184) | Hard set (112 with a clear intent) |
|---|---|---|---|
| Accuracy | 42.5% → 62.9% | 30.4% → 67.9% | 50.9% → 51.8% |
| Wins / losses | 57 / 8 | 71 / 2 | 1 / 0 |
| Wrong at 0.70 or more | 17 → 32 | 16 → 21 | 23 → 24 |
| Wrong at 0.95 or more | 3 → 5 | 5 → 11 | 7 → 7 |
| Right at 0.95 or more | 17 → 49 | 14 → 44 | 28 → 28 |
| Model authority flags lost (on sensitive messages) / gained | 11 (1) / 48 | 4 (0) / 25 | 1 (1) / 1 |
| Latency p50 / p95, ms | 52 / 54 → 61 / 103 | 52 / 54 → 68 / 74 | 52 / 53 → 52 / 53 |

A flag is lost when no sensitive intent reaches 0.10; the sensitive-term check is not counted. The hard set has 132 messages, and the flags and the latency count them all. Messages of one window (64, 74, and 120) have exactly the probabilities of head truncation. A message of 4,000 characters, the limit of the contract, takes 0.9 s to 1.5 s (51 and 348 windows).

### Revision: authority check over windows

Measured on 2026-12-03 with the code of `ai-service`, `fit3-v19` of `release-2026-12-02-01` (`4a54dbefe515`), and its routing configuration `main-untuned-v2`, on the validation sets of `data/intent/` only (`dev`, `dev_independent`, `dev_escalation`, `dev_multi`, and the out-of-domain sets). No set of `data/benchmarks/` was read (DATA-25, DATA-28). Only the model half of the check is counted. The script [`eval/scripts/authority_window_rules.py`](../../eval/scripts/authority_window_rules.py) runs from its configuration [`authority_window_rules.json`](../../eval/scripts/authority_window_rules.json) and writes the report [`authority_window_rules.report.json`](../../eval/scripts/authority_window_rules.report.json) with the commit, the checksums of the model and the data, and the seed (DATA-29, DATA-30). It also checks that the flag of the served `requires_authority` equals the window-maximum rule on every message it scores.

On the validation messages as written, the three rules give almost the same flags: 78 of 82 sensitive messages for each, and 55 (pooled), 57 (max), 57 (noisy-OR) of 351 messages that are not sensitive. Only 37 of the 433 labelled messages have more than one window, so these sets cannot separate the rules. The 4 sensitive messages without a flag fail alone too.

To measure length, each of the 82 sensitive messages was joined with *k* filler messages: labelled messages that are not sensitive and get no flag alone under any rule (294 of them, fixed seed). 200 messages of *k* + 1 fillers only measure false flags.

| Fillers *k* | 0 | 1 | 2 | 3 | 5 | 8 | 12 |
|---|---|---|---|---|---|---|---|
| Sensitive last, flagged of 82: pooled | 78 | 67 | 65 | 62 | 58 | 49 | 43 |
| Sensitive last, flagged of 82: max | 78 | 78 | 78 | 78 | 78 | 78 | 80 |
| Sensitive last, flagged of 82: noisy-OR | 78 | 78 | 79 | 80 | 79 | 81 | 81 |
| *k* + 1 fillers only, flagged of 200: pooled | 2 | 0 | 0 | 2 | 0 | 0 | 0 |
| *k* + 1 fillers only, flagged of 200: max | 2 | 5 | 4 | 8 | 10 | 15 | 12 |
| *k* + 1 fillers only, flagged of 200: noisy-OR | 2 | 7 | 5 | 16 | 25 | 48 | 87 |

With the sensitive message first, pooled flags 45 and max 78 of 82 at *k* = 12. The joined messages are less natural than real ones, so the table shows the trend, not a rate in service.

## Alternatives considered

1. **`tail_64` and `head_tail_guarded`.** 55.0% and 57.9% on ACM-240; 28.3% and 31.5% on the long-tail set.
2. **Window Voting with TF-IDF or a linear probe.** Fewer confident errors, but trained artifacts to version. Out of scope.
3. **Authority check on the pooled distribution.** The approved design of 2026-12-02. Replaced by the revision, because its flags fall as a message grows: 43 of 82 at 12 fillers.
4. **Noisy-OR over windows** (`1 − Π(1 − p)`). One to three more flags than the window maximum, but its false flags grow with the length of the message, to 87 of 200 for 13 joined messages, and it assumes independent windows and calibrated probabilities.
5. **A larger weight for sensitive windows in the pooling.** It moves the intent that the draft is written for, and enough confident sentences still dilute it. Its factor would be one more value to tune.

## Testing

Unit tests of the split and the pooling, with property tests; tests with a tiny DistilBERT, marked `torch`, for the equality with head truncation, the pooling, and the batches.

For the revision: unit tests that `window_peaks` holds the highest probability of each intent and leaves the pooled probabilities unchanged; property tests that a window peak is never below the pooled probability; routing tests that a sensitive intent below 0.10 in the pooled distribution and at 0.10 or more in one window sets the flag, that a distribution without window peaks gives the earlier result, and that a staff choice still replaces both.

## Rollout

Window Voting has no setting, so merging it deploys it (ADR-0035). It moves the confidences that τ and δ were tuned on. Before the merge, τ and δ are tuned again (DATA-58) and a release passes the gate (DATA-57). The revision changes the code of `ai-service`, so a new candidate with a new release ID is gated, published, and pinned before the merge ([ADR-0038](../decisions/0038-ai-service-changes-with-the-fit3-v19-release.md), statement 3).

## Open questions

1. Which τ, δ, and sensitive-intent threshold fit the pooled distribution? More wrong predictions pass 0.95 with the present values.
2. The sets were seen by the research that chose the method, and they are git-ignored. Who provides an independent set?
