# Design: Window Voting

- **Status:** Approved
- **Owner:** ai-service
- **Reviewers:** owners of `ai-service`, `backend`, `frontend`, and the contracts gatekeeper
- **Last reviewed:** 2026-12-02
- **Related:** FR-01, FR-06, [DATA-57, DATA-58, DATA-59](../rules/data-and-ml.md)

## Summary

The intent model reads 64 tokens and learned on short messages, so a request inside a long message is diluted or cut off. Window Voting classifies every window of a message with the unchanged `fit3-v19` and pools the windows by their confidence.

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

### Data and contracts

No contract, schema, or migration changes. The intent output keeps one intent and its confidence.

### Errors and guardrails

- A model output that is not a score for every intent raises `IntentModelError`, for each window.
- The sensitive-term half of the authority check reads the whole message. The model half reads the pooled distribution, so a sensitive intent in one window can fall below its threshold (FR-06).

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

## Alternatives considered

1. **`tail_64` and `head_tail_guarded`.** 55.0% and 57.9% on ACM-240; 28.3% and 31.5% on the long-tail set.
2. **Window Voting with TF-IDF or a linear probe.** Fewer confident errors, but trained artifacts to version. Out of scope.

## Testing

Unit tests of the split and the pooling, with property tests; tests with a tiny DistilBERT, marked `torch`, for the equality with head truncation, the pooling, and the batches.

## Rollout

Window Voting has no setting, so merging it deploys it (ADR-0035). It moves the confidences that τ and δ were tuned on. Before the merge, τ and δ are tuned again (DATA-58) and a release passes the gate (DATA-57).

## Open questions

1. Which τ, δ, and sensitive-intent threshold fit the pooled distribution? More wrong predictions pass 0.95 with the present values.
2. Is the loss of two authority flags on sensitive messages acceptable against the gain (FR-06)?
3. The sets were seen by the research that chose the method, and they are git-ignored. Who provides an independent set?
