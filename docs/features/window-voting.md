# Window Voting

> **Status:** Draft · **Owner:** ai-service · **Last reviewed:** 2026-12-02

Window Voting classifies a message window by window and pools the results into one intent distribution. This guide is for developers who run, read, or change it. The reasons and the measurements are in the [design](../design/window-voting.md).

## How a message is classified

1. Placeholders are normalized (DATA-59).
2. The message is split into sentences: after `.`, `!`, `?`, or `;` and whitespace, at a line break, and at a spaced dash. A sentence of one or two words joins the one before it.
3. A sentence of at most 36 content tokens is one window. A longer one becomes windows of 24 tokens, one every 12 tokens.
4. One window: the model reads the whole message, exactly as without Window Voting.
5. Several windows: the model reads each one, with its own `[CLS]` and `[SEP]`. Each distribution weighs `exp(-2 * entropy)`, and the weighted mean is the distribution of the message.

## What it does not change

- The weights, the architecture, the tokenizer, and `max_length` of `fit3-v19`.
- The `IntentClassifier` port: one distribution, one top intent, the same confidence.
- Retrieval, the sensitive-term check, and drafting, which read the whole message.

## Where it is

- Rules: `ai-service/app/intent/domain/window_voting.py`, pure and without torch.
- Model calls: `DistilBertClassifier` in `ai-service/app/intent/adapters/distilbert_model.py`, at most 32 windows in one call.

It has no setting and no dependency of its own.
