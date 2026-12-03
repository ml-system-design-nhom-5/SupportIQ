# Window Voting

> **Status:** Draft · **Owner:** ai-service · **Last reviewed:** 2026-12-03

Window Voting classifies a message window by window and pools the results into one intent distribution. This guide is for developers who run, read, or change it. The reasons and the measurements are in the [design](../design/window-voting.md).

## How a message is classified

1. Placeholders are normalized (DATA-59).
2. The message is split into sentences: after `.`, `!`, `?`, or `;` and whitespace, at a line break, and at a spaced dash. A sentence of one or two words joins the one before it.
3. A sentence of at most 36 content tokens is one window. A longer one becomes windows of 24 tokens, one every 12 tokens.
4. One window: the model reads the whole message, exactly as without Window Voting.
5. Several windows: the model reads each one, with its own `[CLS]` and `[SEP]`. Each distribution weighs `exp(-2 * entropy)`, and the weighted mean is the distribution of the message.
6. Several windows: the highest probability of each intent in any window is kept as `window_peaks`.

## How the authority check reads it

The model half of the authority check compares, for each sensitive intent, the higher of its pooled probability and its window peak with `sensitive_intent_min_probability` (FR-06). A vague sensitive sentence is an unsure window, which barely counts in the pool, so the peak keeps other sentences from hiding it. The intent, its confidence, τ, δ, and the rerank read only the pooled distribution. The reasons and the measurements are in the [design](../design/window-voting.md#revision-authority-check-over-windows).

## What it does not change

- The weights, the architecture, the tokenizer, and `max_length` of `fit3-v19`.
- The `IntentClassifier` port: one distribution, one top intent, the same confidence.
- Retrieval, the sensitive-term check, and drafting, which read the whole message.
- The routing configuration and its thresholds.

## Where it is

- Rules: `ai-service/app/intent/domain/window_voting.py`, pure and without torch.
- Authority check: `requires_authority` in `ai-service/app/suggestions/domain/routing_rules.py`.
- Model calls: `DistilBertClassifier` in `ai-service/app/intent/adapters/distilbert_model.py`, at most 32 windows in one call.

It has no setting and no dependency of its own.
