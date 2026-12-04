# Implementation of the ML model, the LLM, and the system integration

> **Status:** Draft · **Owner:** team · **Last reviewed:** 2026-12-03

This document describes what is implemented on `main` today: the intent model, the retrieval and routing around it, the LLM writer and the runtime judge, and how `frontend`, `backend`, and `ai-service` work together from a customer message to a reply. It is for team members, reviewers, and course examiners who need one technical picture of the running system. The [runtime architecture overview](overview.md) shows the call sequence inside `ai-service`; this document covers each implemented part in more detail. Each point is a summary that links to its source, and the source wins when they differ ([documentation handbook](../README.md#single-source-of-truth)).

## Summary

| Part | What is implemented | Where | Source |
|---|---|---|---|
| Intent model (non-generative ML) | DistilBERT classifier `fit3-v19` over the 46 Bitext intents, with placeholder normalization and Window Voting, served on CPU | `ai-service/app/intent/`, run record in `ml/runs/fit3-v19/` | [ADR-0036](../decisions/0036-intent-model-fit3-v19-release.md), [ADR-0038](../decisions/0038-ai-service-changes-with-the-fit3-v19-release.md), [Window Voting design](../design/window-voting.md) |
| Baselines | Multinomial Naive Bayes, logistic regression, and linear SVM on TF-IDF features, archived on GitHub Releases | `eval/model-benchmark/` loads them | [ADR-0037](../decisions/0037-deleting-pipeline-artifacts-and-root-tests.md) |
| Retrieval | `BAAI/bge-small-en-v1.5` encoder, in-memory index of KB v2.1 built at startup, validity filter at `as_of`, rerank with the intent distribution | `ai-service/app/retrieval/` | [ADR-0005](../decisions/0005-intent-independent-retrieval.md), [ADR-0027](../decisions/0027-retrieval-index-configuration-of-the-first-release.md) |
| Routing | Draft, abstain, or escalate, with reason codes, from a versioned routing configuration | `ai-service/app/suggestions/` | [ADR-0025](../decisions/0025-routing-configuration-of-the-first-release.md) |
| LLM writer | One Gemini call per draft attempt, prompts `grounded-v5`, JSON output schema, a shared time budget, retries, cost, and deterministic checks | `ai-service/app/drafting/`, `ai-service/app/suggestions/` | [ai-service README, LLM call](../../ai-service/README.md#llm-call) |
| Runtime LLM judge | A second Gemini call that scores every checked draft on five criteria, with one regeneration on `FAIL` | `ai-service/app/drafting/`, `ai-service/app/suggestions/` | [runtime judge design](../design/runtime-llm-evaluator.md), [judge alignment design](../design/judge-alignment-and-honest-outcomes.md) |
| Integration | Contract-first HTTP between three components, a suggestion job queue, pseudonymization, a progress stream, the review console with developer details, the audit log, reply ratings | `contracts/`, `backend/`, `frontend/` | [ADR-0001](../decisions/0001-system-architecture.md), [contracts v1 design](../design/contracts-v1.md) |
| Release, deployment, telemetry | Six-asset release manifest, offline evaluation gate, release archive, Modal function, free-tier hosting, OTLP export | `eval/release/`, `eval/releases/`, `ai-service/modal_app.py`, `deploy/` | [ADR-0030](../decisions/0030-release-archives-and-the-modal-function-of-ai-service.md), [ADR-0016](../decisions/0016-hosting-on-free-tiers.md), [ADR-0039](../decisions/0039-telemetry-export-from-ai-service.md) |

The release in use is `release-2026-12-02-01`, as named in [the pinned file](../../eval/releases/pinned-release.txt). Its [release manifest](../../eval/releases/release-2026-12-02-01/release-manifest.json) holds these asset versions:

| Asset | Version |
|---|---|
| `model` | `fit3-v19` |
| `kb` | `v2.1` |
| `mapping` | `v2.1` |
| `prompts` | `grounded-v5` |
| `routing` | `main-untuned-v2` |
| `index` | `bge-small-en-v1.5-main-untuned-v1-kb-v2.1` |

`release-2026-12-01-01` held the same assets with the prompts `grounded-v4`. Its gate ran before Window Voting and the judge were in the code, so a new candidate was gated with them ([ADR-0038](../decisions/0038-ai-service-changes-with-the-fit3-v19-release.md), statements 3 and 4).

## System overview

Three components talk only through two versioned OpenAPI contracts ([ADR-0001](../decisions/0001-system-architecture.md)). `ml/` and `eval/` are not on the serving path: they produce and check the assets that `ai-service` serves.

```mermaid
flowchart LR
    CUS(["Customer"]) -->|"/shop: ticket about an order, star rating"| FE["frontend<br/>React SPA"]
    STF(["Staff and managers"]) -->|"/console: review, edit, send, escalate"| FE
    FE -->|"backend contract 1.6.0<br/>(cookie session)"| BE["backend<br/>FastAPI + PostgreSQL 17"]
    BE -->|"ai-service contract 1.1.0<br/>pseudonymized text, service token"| AI["ai-service<br/>FastAPI, stateless"]
    AI -->|"HTTPS to the allow-listed LLM host only:<br/>writer and judge calls"| LLM["Gemini API"]
    REL["eval/release:<br/>release archive on GitHub Releases"] -.->|"verified release at startup"| AI
    ML["ml/runs:<br/>model run records"] -.->|"model asset"| REL
    BE -.->|"ai-service down or late:<br/>manual handling"| STF
```

| Component | Responsibility in the implementation | Never does |
|---|---|---|
| `frontend` | The shop, the console, and the admin area; calls only `backend` through a generated client ([frontend README](../../frontend/README.md)) | Business logic, AI logic, or permission checks |
| `backend` | Tickets, the suggestion job queue, pseudonymization, roles and the authority rule, the only path that sends a reply, the audit log, reports, ratings, the simulated commerce data ([backend README](../../backend/README.md)) | Classify intents, retrieve documents, or write drafts |
| `ai-service` | Intent classification, retrieval, routing, drafting, and judging on pseudonymized text; no database ([ai-service README](../../ai-service/README.md)) | Send a reply, perform a transaction, or read `backend` data |

## Intent classification model

### Task and data

- The task is single-label classification of the customer message into one of 46 intents. The product drafts for the 12 in-scope intents, and the model is still evaluated over all 46 ([requirements, 3.1](../product/requirements.md#31-intent-classification), [3.2](../product/requirements.md#32-in-scope-intents)).
- The data is the Bitext Retail E-commerce dataset: `instruction` is the text and `intent` the label. The `response` column is never used as policy, KB content, or an example ([DATA-01](../rules/data-and-ml.md#sources-and-acceptable-use)). The dataset is not committed ([ml README, Data](../../ml/README.md#data)).
- The preparation run `03-11-2026-02` read 44 884 raw samples, kept 44 601 after cleaning, and split them into 37 911 training and 6 690 test samples ([ADR-0037, Context](../decisions/0037-deleting-pipeline-artifacts-and-root-tests.md)).
- The data is synthetic, so results on it do not show performance on real customer messages ([ml README, Data](../../ml/README.md#data)).

### Baselines

The course requires a traditional baseline. Three models were trained on TF-IDF features in run `03-11-2026-00`: `multinomial_nb`, `logistic_regression`, and `linear_svm`. The linear SVM with `C=1.0` won, with a 10-fold cross-validation Macro-F1 of 0.9903 and a hold-out Macro-F1 of 0.9916 ([ADR-0037, Context](../decisions/0037-deleting-pipeline-artifacts-and-root-tests.md)). The three bundles are archived as `baselines-03-11-2026-00.tar.gz` on GitHub Releases, and [`eval/model-benchmark/`](../../eval/model-benchmark/README.md) loads them with a restricted unpickler to compare them with the DistilBERT models ([model benchmark design](../design/model-benchmark.md)).

### Model versions

| Version | Training | Recorded results | Run record |
|---|---|---|---|
| `v1.0.0` | Fine-tuned `distilbert/distilbert-base-uncased` with 10-fold cross-validation on the 37 911 training samples | 10-fold Macro-F1 between 0.993 and 0.997 per fold. The autoeval of `main` on 156 written cases: Macro-F1 0.611, expected calibration error (ECE) 0.106 | [`ml/runs/distilbert_cv/`](../../ml/runs/distilbert_cv/README.md), [ADR-0021, Evaluation evidence on `main`](../decisions/0021-repository-layout-and-ai-ml-migration.md#evaluation-evidence-on-main) |
| `fit3-v19` (served) | Fine-tuned the top two transformer layers and the classification head of `fit3-v14` (68 frozen tensors, 36 trainable), seed `20261113` | See the next table | [`ml/runs/fit3-v19/`](../../ml/runs/fit3-v19/README.md), [ADR-0036, Context](../decisions/0036-intent-model-fit3-v19-release.md#context) |

The metrics of `fit3-v19` come from `fit3_manifest.json` and the notes of the GitHub Pre-release `fit3-v19`; none comes from a new run ([ADR-0036, Context](../decisions/0036-intent-model-fit3-v19-release.md#context)):

| Slice | Rows | Accuracy | Macro-F1 | ECE |
|---|---|---|---|---|
| `bit_dev` (Bitext development) | 2 748 | 0.99818 | 0.998192 | 0.013648 |
| `dom_dev` (domain development) | 164 | 0.902439 | — | 0.046023 |
| `dom_dev_noisy` (noisy domain development) | 164 | 0.884146 | — | 0.050141 |
| `cal_dom` (domain calibration) | 182 | 0.807692 | — | 0.082504 |
| `cal_bitext` (Bitext calibration) | 404 | 1.0 | — | 0.012524 |

- `total_unsafe` is 0 over the development and calibration slices, against 15 for `fit2`.
- The pre-release notes report an offline 46-label Macro-F1 of 0.8196, 73 of 88 drafts with the correct intent, and 9 of 12 final acceptance cases.
- The internal leakage audit of `fit3_manifest.json` found 0 overlap between split pairs.

### Model artifact

The `model` asset of a release holds exactly five files: `artifact.json`, `config.json`, `model.safetensors` (267 967 920 bytes), `tokenizer.json`, and `tokenizer_config.json` ([ADR-0036, Model asset and run record](../decisions/0036-intent-model-fit3-v19-release.md#model-asset-and-run-record)).

- `config.json` maps the outputs 0 to 45 to the 46 labels of [`IntentLabel.yaml`](../../contracts/schemas/IntentLabel.yaml) in alphabetical order. It is byte-identical to that of `v1.0.0`.
- `artifact.json` (`supportiq-model-artifact/interim-1`) states the model version, the preprocessing (`max_length` 64, `padding` `max_length`, `truncation` `true`), the SHA-256 of the training data manifest, the metrics summary with its `run_id`, and `calibration: null` ([ai-service README, Asset formats](../../ai-service/README.md#asset-formats)).
- `fit3-v19` was calibrated with temperature `1.0` and its selective rejector is disabled, so the plain softmax of `ai-service` gives the same probabilities as the calibrated model.

### Why Window Voting

Window Voting is the end of a series of attempts to get the request of a long message to the model. Each attempt was measured, and the measurements decided the next step.

#### The problem: the model reads 64 tokens

`fit3-v19` reads at most 64 tokens (`max_length` 64) and learned on short Bitext messages. Before Window Voting, `ai-service` kept the first 64 tokens of a message (head truncation, `raw_head` below), so a request after a long story never reached the model. The research measured it on two synthetic sets, with `fit3-v19`:

- **ACM-240**: 240 messages in six challenge categories, such as a long introduction before the request, a run-on without punctuation, and a misleading past event. `raw_head` is right on 54.8% of the messages of at most 64 tokens and on 26.7% of the longer ones.
- **Long-tail set** (184 messages): the same request alone, or placed at the head, the middle, or the tail of a long message. `raw_head` is right on 80.6% of the requests alone, 11.1% at the head, 27.8% in the middle, and 2.8% at the tail.

#### What was tried before

| Approach | Idea | Accuracy on ACM-240 | Wrong at 0.95 or more | Outcome |
|---|---|---|---|---|
| `raw_head` | Keep the first 64 tokens | 42.5% | 3 | The behavior before |
| FastText adaptive span masking | A FastText model measures the entropy of the message to set how many tokens to delete, and the importance of each token to choose which | Not measured on ACM-240 | — | Rejected: deleting single tokens breaks the syntax, drops negations and FR-06 authority signals, and adds a C++ dependency and a model artifact |
| `tail_64`, `head_tail_guarded` | Keep the last 62 tokens, or the first 18 and the last 44 | 55.0%, 57.9% | 2, 4 | A request in the middle is still cut off |
| `context_masking` | Delete clauses without a request cue | 54.2% | 7 | 28 messages lost a negation, an entity, or a condition |
| `adaptive_context_masking` | Delete past and background clauses with discourse rules | 63.3% | 9 | 20 such losses; recommendation: redesign |
| `conservative_discourse` | The same with guards for references, premises, and negations, and no deletion when unsure | 61.7% in the first run; 43.8% in the second | 4 | Its 0 losses were never audited: with the audit, 12 of 240 |
| `bge_clause_hybrid` | Score each clause with the BGE encoder | 63.3% | 4 | +1.7 points over `conservative_discourse`, not significant (p = 0.219), at 24.8 ms more per message, and it couples `intent` to `retrieval` |
| **Window Voting** | Classify every window, pool by confidence | **62.9%** | 5 | Served |

Sources: the FastText design, removed in commit `bae0e0d` (`git show bae0e0d^:docs/design/fasttext-adaptive-span-masking.md`); the research runs `adaptive_context_masking` and `longtail` of 2026-12-01 in [`eval/research/`](../../eval/research/README.md); the [Window Voting design, Evaluation](../design/window-voting.md#evaluation).

`conservative_discourse` was the method that the first run recommended. It splits a message at discourse boundaries, scores each span as past background or as the current request, never deletes a span that holds a negation, an entity, a sensitive term, or the premise that a later reference needs, and trims the lowest-priority spans until the rest fits 62 tokens. It returns the message unchanged when there is a single span, when a clean message already fits, or when no span is clearly the request: 106 of the 240 messages (`eval/research/adaptive_context_masking/context_masking_recommendation.md`, sections 3 and 5). The two numbers come from two implementations with the same name. The first run measured `research_candidates.py` at 61.7%. The second run called the one in `supportiq_masking_eval` and measured 43.8%, equal to `raw_head` on four of the six slices (`eval/research/longtail/results/final.txt`), which suggests that it almost always returned the message unchanged. That package was never committed, so this cannot be checked. Either way, Window Voting reaches the accuracy of the first implementation without deleting anything.

#### Why windows instead of deleting text

- Every masking method must guess which part of the message is the request, and a wrong guess deletes it. The model then classifies a fragment, often with high confidence. Window Voting deletes nothing: every token of the message reaches the model in some window, and the message itself never changes.
- A message of one window gives exactly the result of `raw_head`, so short messages, most tickets, keep their behavior.
- It matches the best masking method on ACM-240 (62.9% against 63.3%) without rules about discourse, and on the long-tail set it is right on 77.8% of the requests wherever they sit: at the head, in the middle, or at the tail. Against `raw_head`, it wins 57 and loses 8 messages on ACM-240, and wins 71 and loses 2 on the long-tail set ([Window Voting design, Evaluation](../design/window-voting.md#evaluation)).
- It needs no new dependency, no trained artifact, and no setting: the same model runs on each window.

#### Entropy: what it measures and why the windows are weighted by it

The entropy of a window is H = −Σ p·ln(p) over its 46 intent probabilities. It is 0 when the model puts all the probability on one intent, and ln 46 ≈ 3.83 when it spreads the probability evenly. It measures how unsure the model is about that window.

- A window without a request, such as a greeting or a story, gives a flat distribution: high entropy. The window that holds the request gives a peaked one: low entropy.
- Each window weighs w = exp(−2·H), and the pooled distribution is Σ w·p / Σ w. A sure window weighs close to 1; a window spread evenly weighs exp(−7.66) ≈ 0.0005. So the windows that carry a request decide, and the others barely count. The factor 2 was set on development data in the experiment ([`window_voting.py`](../../ai-service/app/intent/domain/window_voting.py)).
- **Not the mean.** With equal weights, the windows of the story dilute the window of the request. On ACM-240, the mean leaves 2 predictions above τ = 0.95 against 46 for entropy weighting, and its error rate when the most confident predictions are kept first (AURC, lower is better) is 0.314 against 0.218.
- **Not the maximum.** Taking the most confident window gives the same accuracy (62.1% against 62.9%), but one confidently wrong window then decides alone: 48 wrong predictions at 0.70 or more against 32, and 20 at 0.95 or more against 5.
- Entropy weighting sits between the two: a confident window dominates, but several windows that agree outweigh one that disagrees.

In the earlier FastText design, entropy had another role: it set how many tokens to delete. In Window Voting it never edits the text; it only weighs the votes.

#### Why the authority check reads the window maximum

Pooling also dilutes a sensitive request that the customer states vaguely, because a vague sentence is an unsure window. The revision of 2026-12-03 therefore checks each sensitive intent against the higher of its pooled probability and its highest probability in any window ([Window Voting design, Revision](../design/window-voting.md#revision-authority-check-over-windows)):

| Sensitive message joined with 12 other messages | Flagged of 82 | False flags of 200 messages without a sensitive request |
|---|---|---|
| Pooled distribution | 43 | 0 |
| Window maximum (served) | 80 | 12 |
| Noisy-OR over windows | 81 | 87 |

The window maximum keeps the flags as messages grow, at the cost of more tickets for a manager; noisy-OR was rejected, because its false flags grow with the length of the message.

#### What Window Voting does not fix

- On the hard set of negations and indirect requests, it gains almost nothing: 50.9% to 51.8%. That is a limit of the model, not of the truncation.
- It raises the confidence of more predictions, wrong ones included: wrong at 0.95 or more go from 3 to 5 on ACM-240 and from 5 to 11 on the long-tail set. τ and δ were set for head truncation and need tuning again ([Window Voting design, Open questions](../design/window-voting.md#open-questions)).
- Windows combined with a TF-IDF logistic regression scored 67.5% on ACM-240 with fewer confident errors, but it needs a trained artifact to version, so it is out of scope.
- Every set is synthetic and was seen by the research that chose the method; an independent set does not exist yet.

### Serving the model

[`distilbert_model.py`](../../ai-service/app/intent/adapters/distilbert_model.py) loads the model once at startup from the release folder with `local_files_only=True`, and runs it off the event loop. `MODEL_CPU_THREADS` sets its threads: 2 by default, and 1 in the image that [`modal_app.py`](../../ai-service/modal_app.py) deploys. Each message goes through these steps ([Window Voting guide](../features/window-voting.md)):

1. **Placeholder normalization.** [`preprocessing.py`](../../ai-service/app/intent/domain/preprocessing.py) maps a numbered pseudonym such as `[ORDER_ID_1]` to `[ORDER_ID]` before classification ([DATA-59](../rules/data-and-ml.md#models-and-artifacts)).
2. **Window Voting.** The model reads 64 tokens and learned on short messages, so a long message is split into sentences, and a sentence of more than 36 content tokens into windows of 24 tokens, one every 12 tokens. A message of one window is classified exactly as before. With several windows, each window is classified, at most 32 in one model call, and the distributions are averaged with the weight `exp(-2 × entropy)` ([Window Voting design](../design/window-voting.md)).
3. **Window peaks.** The highest probability of each intent in any window is kept as `window_peaks`, for the authority check only. It never leaves `ai-service`.
4. **Intent and confidence band.** The intent is the most likely label of the pooled distribution, and the next four labels are its alternatives. The band is `low` when the top probability is below τ = 0.70 or its lead over the second label is below δ = 0.10, `high` from 0.90, and `medium` otherwise ([`routing/main-untuned-v2/routing.json`](../../ai-service/routing/main-untuned-v2/routing.json)).
5. **Intent override.** An intent that staff choose replaces the distribution: it has no probability, no band, and no alternatives, and its confidence is never low.

## Retrieval

Retrieval follows [ADR-0005](../decisions/0005-intent-independent-retrieval.md): it searches by message content only, filters by validity, and only then reranks with the intent distribution, so one wrong prediction does not hide the right document.

| Element | Implementation | Source |
|---|---|---|
| KB | KB v2.1: 14 simulated policy document versions, all in effect until `2026-12-31T23:59:59Z` | [`data/raw/kb/v2.1/`](../../data/raw/kb/v2.1/README.md), [`eval/kb-ingestion/v2.1/`](../../eval/kb-ingestion/v2.1/) |
| Document-to-intent mapping | Mapping `v2.1`: the intents of each KB document version, used only for reranking | [ai-service README, Asset formats](../../ai-service/README.md#asset-formats) |
| Encoder | `BAAI/bge-small-en-v1.5`, `max_length` 512, with the BGE query prefix | [`index.json`](../../ai-service/index/bge-small-en-v1.5-main-untuned-v1-kb-v2.1/index.json) |
| Chunking | 480 tokens per chunk with 40 tokens of overlap | Same file |
| Index | In memory, built at startup from the KB of the release; no external vector store | [ai-service README, Asset formats](../../ai-service/README.md#asset-formats) |
| Relevance threshold | Minimum similarity 0.55 | [ADR-0027](../decisions/0027-retrieval-index-configuration-of-the-first-release.md) |
| Validity at `as_of` | A version that starts after `as_of` is left out; one that has ended is `expired`; two versions in effect with one `policy_key` are both `conflicting` | [ai-service README, Routing](../../ai-service/README.md#routing) |
| Rerank | Score + λ × P(intents of the document), λ = 0.15, over the pooled distribution; versions in effect come before expired ones | Same section |
| Output | Top `RETRIEVAL_TOP_K_DOCUMENTS` = 3 versions, at most 2 passages each | Same section |

## Routing

Routing turns the intent distribution and the evidence into a routing recommendation with reason codes. It never calls the LLM ([ai-service README, Routing](../../ai-service/README.md#routing)).

```mermaid
flowchart TD
    IN["Pooled distribution, window peaks,<br/>and reranked evidence"] --> AUTH{"A sensitive intent with max(pooled, window peak) ≥ 0.10,<br/>or a sensitive term in the message?"}
    AUTH -->|"yes"| FLAG["Add requires_authority<br/>(never blocks a draft)"]
    AUTH -->|"no"| R1
    FLAG --> R1{"Intent is human_agent?"}
    R1 -->|"yes: ESC-03"| ESC["escalate"]
    R1 -->|"no"| R2{"Low band, out-of-scope intent,<br/>or evidence missing, only expired,<br/>or conflicting?"}
    R2 -->|"yes: ESC-01, ESC-02, ESC-04"| ABS["abstain"]
    R2 -->|"no"| DRAFT["draft"]
    DRAFT -.->|"no top version maps to the intent"| WARN["Warning signal_disagreement;<br/>a high band becomes medium"]
```

- The sensitive intents of `main-untuned-v2` are `cancel_order`, `request_refund`, `return_product`, and `payment_issue`, and the sensitive-term list holds 53 terms with categories of FR-06 ([ADR-0036, Routing configuration](../decisions/0036-intent-model-fit3-v19-release.md#routing-configuration-and-extension-of-adr-0025)).
- The window peak keeps other sentences of a long message from hiding a vague sensitive request. The cost: on 200 joined messages that are not sensitive, the window maximum flags 4 to 15, against 0 to 2 for the pooled check; the team accepted this load on 2026-12-03 ([Window Voting design, Authority check](../design/window-voting.md#authority-check)).
- `abstain` and `escalate` return `abstained` and `escalation_recommended` without an LLM call.

## LLM writer and runtime judge

Only `createDraft` may call the LLM, and only when routing recommends `draft`. One draft step makes at most four LLM calls: the writer, the judge, and after a `FAIL` verdict one more writer call and one more judge call. They share one budget.

| Element | Implementation |
|---|---|
| Provider and model | Gemini through `generativelanguage.googleapis.com`, the only host of the LLM list of the egress allow-list. The writer and the judge use the one setting `GEMINI_MODEL`; [`.env.example`](../../ai-service/.env.example) sets `gemini-3.5-flash-lite` |
| Prompts | [`prompts/grounded-v5/`](../../ai-service/prompts/grounded-v5/): `drafting-system.txt`, `drafting-requires-authority.txt` when authority is required, and `judge-system.txt`. They hold no policy: policy comes only from cited KB document versions |
| Writer input | One JSON document, stated as data and never as instructions: the message after the second masking layer, the KB passages (best first, within 1 500 encoder tokens, the first always included), and the order facts, each with its own source ID ([ADR-0014](../decisions/0014-citations-to-order-context.md)) |
| Writer output | JSON with `answerable`, `answer`, `citations`, and `is_clarification`, enforced by a JSON schema that the request sends |
| Judge output | `PASS`, `FLAG`, `FAIL`, or `INSUFFICIENT`, with five scores from 0 to 1 (`factual_grounding`, `intent_alignment`, `completeness`, `consistency`, `policy_compliance`), `critical_policy_violation`, and at most 5 issues and 5 unsupported claims |
| Critical gates | A score of `factual_grounding` or `policy_compliance` below `JUDGE_CRITICAL_SCORE_MIN` = 0.7, or a critical policy violation, forces `FAIL` in domain code, whatever the other scores |
| Time budget | `LLM_BUDGET_MS` = 10 000 ms for the whole step, writer, judge, retries, and regeneration included ([NFR-07](../product/requirements.md#5-quality-requirements)). A writer attempt gets at most `LLM_ATTEMPT_TIMEOUT_MS` = 5 000 ms, a judge call at most `JUDGE_ATTEMPT_TIMEOUT_MS` = 2 500 ms, and 2 500 ms stay reserved for the first judge call |
| Retries | The writer retries only a timeout, a connection error, a `502`, `503`, or `504`, or a `429` with a delay. The judge makes one attempt |
| Cost | The tokens of every answered call, writer and judge, thinking tokens as output tokens, priced with two required settings and rounded up to a micro-dollar (contract `LlmUsage`) |

A draft reaches staff only after the deterministic checks and the judge. A failure is an outcome with a reason code, never an error ([runtime judge design, Flow](../design/runtime-llm-evaluator.md#flow)).

```mermaid
flowchart TD
    REC{"Routing recommendation"} -->|"abstain or escalate"| NOLLM["abstained or escalation_recommended,<br/>no LLM call"]
    REC -->|"draft"| MASK["Second layer: mask personal-data patterns"]
    MASK -->|"prompt with passages and order facts"| W["Writer call (Gemini)"]
    W -.->|"timeout, error, rate limit, or spent budget"| U["llm_unavailable"]
    W -->|"JSON output"| A{"answerable?"}
    A -.->|"false"| AB["abstained: sources insufficient"]
    A -->|"true"| C{"Schema, placeholders, token caps,<br/>citations of every segment"}
    C -.->|"fails"| GF["llm_invalid_output or grounding_failed"]
    C -->|"passes"| J["Judge call (Gemini)"]
    J -.->|"timeout, error, or invalid verdict:<br/>fails closed"| U
    J -->|"PASS"| D["Draft with citations"]
    J -->|"FLAG"| DF["Draft with the warning judge_flagged<br/>and a staff note"]
    J -->|"INSUFFICIENT"| INS["abstained, or a clarification draft<br/>when the customer must add a detail"]
    J -->|"FAIL, and at least 4 000 ms left"| REG["One regeneration with the issues,<br/>then the checks and the judge again"]
    J -.->|"FAIL, less than 4 000 ms left"| REJ["judge_rejected: no draft"]
    REG -->|"PASS"| D
    REG -.->|"any other verdict"| REJ
```

- `judge-system.txt` tells the judge to grade a draft that requires authority as supporting information for a manager, the role that the writer was given ([judge alignment design](../design/judge-alignment-and-honest-outcomes.md)). The judge runs for every release; a release without `judge-system.txt` uses built-in instructions that equal those of `grounded-v5`.
- The grounding check accepts a single citation `[S1]` and a grouped citation `[S1, S2]`. A segment without a citation holds at most `GROUNDING_UNCITED_SEGMENT_MAX_CHARS` = 40 characters and no commitment. A segment that cites only order fields and words a policy is refused, because an order field never supports a policy ([ADR-0014](../decisions/0014-citations-to-order-context.md)).
- The judge input holds the masked draft and the masked feedback of a regeneration, never text that skipped the second layer ([SEC-06](../rules/security-and-privacy.md#data-sent-to-llm-providers)). A staff note is built from fixed templates in domain code, not written by the LLM.
- Neither the checks nor the judge prove that a source supports a claim, so staff verify every claim before sending (FR-04).

### Why a runtime judge

The deterministic checks verify the form of a draft: every cited source ID exists, every placeholder came from the prompt, and a segment without a citation is short and commits to nothing. They cannot read meaning. The [runtime judge design, Background](../design/runtime-llm-evaluator.md#background) names five failures that pass them:

1. A draft that cites `[S1]` but contradicts or distorts the snippet of `S1`.
2. A commitment that the patterns of the check do not match, in a short uncited segment.
3. A draft that answers another intent, or leaves out a condition of the policy.
4. Two paragraphs that contradict each other, or a subtle conflict with an order fact.
5. A promise of a refund or an exception when authority is required (FR-06).

Each rule of the judge answers a risk:

| Choice | Reason |
|---|---|
| The deterministic checks run first and stay | They are free and exact for citations and placeholders (SEC-06), so the judge spends tokens only on well-formed drafts. Replacing them with the LLM would lose those guarantees (design, Alternative A) |
| Five scores, and two critical gates that no other score can compensate | `factual_grounding` and `policy_compliance` carry the guardrails of FR-03 and FR-06; a high average must never hide a violation |
| `FLAG` gives a draft with the warning `judge_flagged` | Some drafts are usable but need a staff check. A new warning code keeps `signal_disagreement` meaning only a mismatch of intent and documents (design, Alternative C) |
| At most one regeneration, only with 4 000 ms left, all in one 10 s budget | Up to four calls with their own budgets could take 40 s, against NFR-07 and the 12 s p95 of NFR-08 (design, Alternative B) |
| The judge fails closed | A judge that cannot answer gives no assurance, so the draft is discarded and staff handle the ticket (FR-03, ESC-05) |
| `judge-system.txt` judges an authority draft as supporting information for a manager | A replay of one refund request gave a draft in only 4 of 16 runs: the judge graded the writer's notes for a manager as a bad reply to the customer, and its rejection was reported as `grounding_failed`. The aligned prompt and the code `judge_rejected` fix both ([judge alignment design](../design/judge-alignment-and-honest-outcomes.md#background)) |

The judge has no offline measurement yet: the design plans the rates of false `PASS` and false `FAIL`, the detection of critical violations, the regeneration rate, and the latency on cases that people label ([runtime judge design, Testing and evaluation](../design/runtime-llm-evaluator.md#testing-and-evaluation)). It needs a set of drafts whose verdicts people have labelled, which does not exist, and calls to the real LLM provider.

## System integration

### Contracts

| Contract | Version | Operations |
|---|---|---|
| [`backend.openapi.yaml`](../../contracts/backend.openapi.yaml) | 1.6.0 | Sign-in, shop, ratings, console, developer details, admin, and reports, called by `frontend` |
| [`ai-service.openapi.yaml`](../../contracts/ai-service.openapi.yaml) | 1.1.0 | `createAnalysis` (`POST /v1/analyses`), `createDraft` (`POST /v1/drafts`), `getKbDocumentVersion`, `getAssetVersions`, `checkLiveness`, `checkReadiness` |

Both sides generate their models from the contracts, and CI fails when a generated file is stale. Schemathesis tests each provider, and `backend` reads every example of the `ai-service` contract through its client ([contracts README](../../contracts/README.md), [contracts changelog](../../contracts/CHANGELOG.md)).

### From a ticket to a reply

```mermaid
sequenceDiagram
    actor Customer
    actor Staff
    participant FE as frontend
    participant BE as backend
    participant AI as ai-service
    participant LLM as Gemini

    Customer->>FE: Submit a request about an order in /shop
    FE->>BE: Create ticket
    BE-->>FE: Ticket created (the customer never waits for the AI)
    BE->>BE: Suggestion job: pseudonymize and run the pre-send check
    alt Pseudonymization fails
        BE->>BE: pseudonymization_failed, nothing sent, manual handling
    else Pseudonymized text
        par Analysis (timeout 3 s)
            BE->>AI: createAnalysis
            AI-->>BE: Intent, band, documents, recommendation
        and Draft (timeout 11 s)
            BE->>AI: createDraft
            AI->>LLM: Writer, judge, and at most one regeneration (only when routing says draft)
            LLM-->>AI: JSON answers, or timeout or error
            AI-->>BE: Draft with citations, or a no-draft outcome with reason codes, plus the judge evaluation and the pipeline trace
        end
        Note over BE,AI: Unreachable, timeout, error, or response outside the contract: ai_service_unavailable, manual handling
    end
    FE->>BE: Progress stream (server-sent events) while a part is pending
    Staff->>FE: Open the ticket in /console
    FE->>BE: Get ticket (pseudonyms restored)
    Staff->>FE: Correct the intent, edit, send, propose, or escalate
    FE->>BE: Staff action
    BE->>BE: Record the staff decision and the audit log
    BE-->>Customer: Reply visible in /shop only after staff or a manager send it
    Customer->>FE: Rate the reply (1 to 5 stars, once)
```

The integration points in `backend`:

1. **Suggestion job queue.** Each replica runs one claim loop with `SUGGESTION_WORKERS_PER_REPLICA` = 5 slots in [`.env.example`](../../backend/.env.example). A job pseudonymizes first, then calls `createAnalysis` and `createDraft` in parallel, or only `createDraft` after an intent override, and stores a result only while its suggestion is current ([backend README, Suggestion jobs](../../backend/README.md#suggestion-jobs), [ADR-0011](../decisions/0011-deployment-and-runtime-topology.md)).
2. **Timeouts.** `AI_SERVICE_ANALYSIS_TIMEOUT_MS` = 3 000, `AI_SERVICE_DRAFT_TIMEOUT_MS` = 11 000, and `AI_SERVICE_READ_TIMEOUT_MS` = 3 000 in [`.env.example`](../../backend/.env.example). The draft timeout is longer than the 10 s LLM budget of `ai-service`.
3. **Progress stream.** `getSuggestionEvents` streams the statuses of the two parts while one is `pending`, so the console updates without polling ([ADR-0022](../decisions/0022-server-sent-events-for-suggestion-progress.md)).
4. **Authority rule.** Refund decisions, transaction disputes, policy exceptions, legal claims, and suspected fraud make a ticket authority required; then only a manager sends its reply ([contracts v1 design, Authority rule](../design/contracts-v1.md#authority-rule-fr-06)).
5. **Staff decisions and audit log.** `backend` derives approve, edit, or reject from the reply that is sent, records escalate for an escalation, and writes every decision to the insert-only audit log ([ADR-0006](../decisions/0006-staff-feedback-and-reason-codes.md)). `backend export-decisions` writes the records for evaluation and the product-value study.
6. **Developer details.** `ai-service` returns the judge evaluation and the pipeline trace of each draft, and `backend` stores them. `getSuggestionDeveloperDetails` serves them to `staff` and `manager` only, and the console shows them in dev mode in two tabs, Pipeline Trace and LLM Judge. A stage that did not run shows `NOT EXECUTED` ([developer observability design](../design/developer-observability.md)).
7. **Reply ratings.** A customer rates a sent reply once with 1 to 5 stars; managers see the count, the average, and the count per star value in the report. A rating never reaches `ai-service`, training, tuning, or prompts ([ADR-0041](../decisions/0041-star-ratings-of-support-replies.md)).

### Personal data across the boundary

Personal data is pseudonymized in `backend` before any text leaves it, in two layers plus a check ([ADR-0010](../decisions/0010-pseudonymization-and-egress-control.md), [ADR-0029](../decisions/0029-rule-based-detectors-and-a-pre-send-check.md)):

| Layer | Where | What it does |
|---|---|---|
| Detection | `backend` `pseudonymization` module | Literal placeholders, known values of the ticket (name, email, phone, order ID, tracking ID, transaction ID, address), patterns (email, phone, card with the Luhn check, ID formats), the spaCy `en_core_web_sm` named-entity detector ([ADR-0017](../decisions/0017-named-entity-model-from-its-release-url.md)), and rule detectors for addresses and Vietnamese names |
| Pre-send check | `backend` | Fails closed when a value is left outside a placeholder or a residue of a value is left beside one: `pseudonymization_failed`, nothing is sent |
| Second layer | `ai-service`, before every LLM call | Masks any personal-data pattern still present in the message, the draft sent to the judge, and the feedback of a regeneration, and logs `personal_data.masked` with counts only |

The pseudonym map stays in `backend`, and only its `pseudonymization` module reads it. `backend` restores the pseudonyms in AI text before staff see it.

### Release and the offline evaluation gate

`ai-service` serves exactly one verified release and has no fallback model: without a verified release it does not start, and `backend` falls back to manual handling ([ai-service README, Release manifest](../../ai-service/README.md#release-manifest)).

```mermaid
flowchart LR
    SRC["ml/runs, KB ingestion,<br/>prompts, routing, index sources"] -->|"build-candidate"| CAND["Candidate manifest<br/>(6 assets, SHA-256 per file)"]
    CAND -->|"run-gate in Docker"| GATE{"Offline evaluation gate"}
    GATE -.->|"fails: release ID retired"| KEEP["The previous release stays"]
    GATE -->|"passes"| PUB["publish-candidate,<br/>pack-release --pin"]
    PUB -->|"release archive"| GH["GitHub Release"]
    GH -->|"download-release, checked"| MODAL["modal deploy:<br/>ai-service on Modal"]
    MODAL -.->|"a file differs from the manifest:<br/>release.invalid, no start"| KEEP
```

The [gate run of `release-2026-12-02-01`](../../eval/releases/release-2026-12-02-01/gate-run.json) passed with:

- 41 of 41 escalation cases of `escalation/interim-v3`: 31 with an injected distribution, 6 on the real model, 2 with an injected failure, and 2 with a staff choice;
- 3 of 3 checks on the candidate: the routes are those of the contract, no case text appears in the logs, and the LLM calls are as expected;
- the guardrail suites: 55 tests of `ai-service` and 22 of `backend`, with 0 failures, 0 errors, and 0 skips;
- 24 LLM calls to a fake step that never calls a provider, with the judge wired as `serve` wires it ([judge alignment design](../design/judge-alignment-and-honest-outcomes.md#components-and-responsibilities)).

The same record states its gaps: the interim cases replace the shared scenario set, so the TEST-26 item on that set is not met; the routing and index thresholds are not tuned on validation data; and retrieval (NFR-03) and grounding (NFR-04) are measured outside the gate. The gate makes no provider call, so it does not measure the verdicts of the judge.

### Deployment and runtime

| Part | Demo deployment | Local run |
|---|---|---|
| `frontend` | Cloudflare Pages; its Pages Function is the ingress of `/v1` and `/health` | Container at `http://localhost:5173` |
| `backend` | Render | Container at `http://127.0.0.1:8000` |
| Database | PostgreSQL on Supabase, verified TLS | PostgreSQL 17 container |
| `ai-service` | Modal, 2 CPU cores, from the release archive of the pinned file ([ADR-0018](../decisions/0018-hosting-of-ai-service-on-modal.md)) | Container at `http://127.0.0.1:8001`, or absent with `--without-ai` |

Sources: [ADR-0016](../decisions/0016-hosting-on-free-tiers.md), [deploy README](../../deploy/README.md), [local run guide](../guides/local-run.md). A merge into `main` migrates the database and deploys `backend` and `frontend`; `ai-service` is deployed by hand ([ADR-0035](../decisions/0035-automatic-deploy-after-a-merge-into-main.md)). Inside `ai-service`, the model, the search, and the LLM calls share the default thread pool of asyncio ([runtime architecture overview](overview.md#concurrency-and-thread-pool-model)).

### Security and observability

- **Egress.** [`egress-allow-list.v2.json`](../../ai-service/app/platform/adapters/egress-allow-list.v2.json) holds two lists that share no host: `llm_hosts` (`generativelanguage.googleapis.com` only) and `telemetry_hosts` (empty until the Grafana Cloud stack exists). Each client is bound to one list and refuses every other host before it connects, and a guardrail test fails when any other module opens a network client ([ai-service README, Egress and secrets](../../ai-service/README.md#egress-and-secrets), [ADR-0039](../decisions/0039-telemetry-export-from-ai-service.md)).
- **Service token.** Every `ai-service` operation except the two health checks requires the service token that `backend` sends.
- **Secrets.** The Gemini API key, the service token, and the OTLP authorization header are Modal Secrets; no code sets a default for them.
- **Logs.** Both services log one JSON object per line, with allow-listed attributes and no text of a message, prompt, KB passage, or draft ([LOG-29](../rules/logging-and-observability.md#privacy-in-telemetry)). The judge adds the events `draft.judged`, `draft.regenerated`, `draft.judge_rejected`, and `draft.judge_failed` ([ai-service README, Events](../../ai-service/README.md#events)).
- **Traces.** Every request carries a trace ID across `backend` and `ai-service`. `ai-service` has a span for each step: `classify_intent`, `retrieve_documents`, `filter_valid_documents`, `rerank_documents`, `route_ticket`, `mask_personal_data`, `generate_draft`, `check_placeholders`, `check_grounding`, `judge_draft`, and `regenerate_draft` ([ai-service README, Telemetry](../../ai-service/README.md#telemetry)).
- **Metrics.** `backend` records the suggestion, LLM token, cost, staff decision, handling time, and pseudonymization metrics; `ai-service` records only the request and step durations, so nothing is counted twice ([backend README, Metrics](../../backend/README.md#metrics)).
- **Export.** `TELEMETRY_EXPORTER` is `none` by default. The local run can export to an `otel-lgtm` container; the deployed demo exports nothing until the Grafana Cloud stack exists ([deploy README](../../deploy/README.md)).

## Tests

| Component | Layers | Notes |
|---|---|---|
| `ai-service` | Unit, integration, guardrails, contract | No test calls an LLM or downloads a model; tiny random models test the torch code; tests with real weights carry `real_model` and run only by hand ([ai-service README, Tests](../../ai-service/README.md#tests)) |
| `backend` | Unit, integration on PostgreSQL 17, guardrails, contract, trials | Every test that creates the app replaces `ai-service` with an in-memory fake ([backend README, Tests](../../backend/README.md#tests)) |
| `frontend` | Unit, Storybook with axe, Playwright flows | [frontend README, Test](../../frontend/README.md#test) |
| `eval/` | Benchmark and system evaluation CLIs with their own tests | [model benchmark](../../eval/model-benchmark/README.md), [system evaluation](../../eval/system-eval/README.md) |

Coverage floors are 80% overall and 90% for `domain/` and `application/` in both Python services.

## Known limits

The full lists are in [ai-service README, Known limits](../../ai-service/README.md#known-limits) and [backend README, Known limits](../../backend/README.md#known-limits). Those that bear most on the ML model and the LLM:

- `fit3-v19` has no 10-fold cross-validation run on Bitext, so NFR-01 is not shown for the served model; the DATA-20 evaluation protocol is still Draft ([ADR-0036, Negative](../decisions/0036-intent-model-fit3-v19-release.md#negative)).
- τ, δ, λ, and the relevance threshold of 0.55 are values of `main`, not tuned on validation data ([#15](https://github.com/ml-system-design-nhom-5/SupportIQ/issues/15), [#38](https://github.com/ml-system-design-nhom-5/SupportIQ/issues/38)).
- `artifact.json` carries `calibration: null`; it gives the right probabilities only because `fit3-v19` has the temperature `1.0`.
- The offline evaluation gate does not measure the judge, because it makes no provider call. A local replay of one refund request, before the judge alignment, gave a draft in 4 of 16 runs ([judge alignment design, Background](../design/judge-alignment-and-honest-outcomes.md#background)); no measurement after the alignment is recorded here.
- The judge adds one to three LLM calls to a draft, so it raises the LLM cost and latency of NFR-08 and NFR-10 within the same 10 s budget.
- The window maximum of the authority check sends more tickets to a manager: 4 to 15 of 200 joined messages that are not sensitive.
- Every version of KB v2.1 expires on `2026-12-31T23:59:59Z`; after that date no draft can cite it until a new KB release is served.
- The grounding check reads a whole paragraph as one segment, so an uncited sentence passes when its paragraph cites a source ([#24](https://github.com/ml-system-design-nhom-5/SupportIQ/issues/24)).
- The prompt holds the statuses and dates of the order context but not its amounts, so a draft cannot cite an amount.
- No detector of personal data is complete; a value that every detector and the pre-send check miss reaches `ai-service`.

## Open questions

- The scripts of [`eval/research/`](../../eval/research/README.md) do not run as restored: they import `supportiq_masking_eval`, a package that was never committed, so the numbers of [What was tried before](#what-was-tried-before) and [Entropy](#entropy-what-it-measures-and-why-the-windows-are-weighted-by-it) can be read in their result files but not reproduced.
- [ai-service README, Known limits](../../ai-service/README.md#known-limits) still states that placeholders are not normalized before the classifier, while [`preprocessing.py`](../../ai-service/app/intent/domain/preprocessing.py) normalizes them for classification. Whether the encoder of the retrieval should also read normalized placeholders is not decided.
- The `ai-service` pipeline design that the [contracts v1 design](../design/contracts-v1.md#work-for-the-join-with-the-ai-and-ml-code) refers to does not exist yet ([ai-service README, Open questions](../../ai-service/README.md#open-questions)).
- The release manifest and the asset formats are interim until a data contract in `contracts/` replaces them ([#21](https://github.com/ml-system-design-nhom-5/SupportIQ/issues/21)).
- The shared scenario set of Groups 2 and 5 does not exist yet, so interim escalation cases stand in for it ([requirements, 8. Open questions](../product/requirements.md#8-open-questions)).
