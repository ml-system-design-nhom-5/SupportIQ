# ADR-0044: A Gemini API key of its own for the runtime judge

- **Status:** Accepted
- **Date:** 2026-12-04
- **Deciders:** project lead, ML engineer
- **Related:** [ADR-0030](0030-release-archives-and-the-modal-function-of-ai-service.md), [ADR-0018](0018-hosting-of-ai-service-on-modal.md), [runtime LLM evaluator design](../design/runtime-llm-evaluator.md), [local run design](../design/local-run.md), [release download design](../design/release-download-and-modal-deploy.md), [SEC-07, SEC-08](../rules/security-and-privacy.md#data-sent-to-llm-providers), [SEC-10, SEC-13](../rules/security-and-privacy.md#secrets), [NFR-07](../product/requirements.md)

## Context

- Each draft makes at least two calls to the Gemini API: the call that writes the draft and the call of the runtime judge, plus one regeneration and its judge call after a `FAIL` verdict ([runtime LLM evaluator design](../design/runtime-llm-evaluator.md)). Both clients used the one setting `gemini_api_key` ([`release_assets.py`](../../ai-service/app/composition_root/release_assets.py)).
- "Rate limits are applied per project, not per API key." Limits are counted in requests per minute, input tokens per minute, and requests per day, and exceeding any one of them returns a rate limit error ([Gemini API: Rate limits](https://aistudio.google.com/docs/rate-limits), read on 2026-12-04). With one key, the judge calls use the same limit as the draft calls, so a rate-limited judge call ends the draft as `llm_unavailable`, because the judge fails closed.
- [ADR-0030, The Modal function](0030-release-archives-and-the-modal-function-of-ai-service.md#the-modal-function), statement 6, requires two keys in the Modal Secret, `GEMINI_API_KEY` and `SERVICE_TOKEN`. The [local run design](../design/local-run.md) asks for one Gemini key and saves it in `.local-run/gemini.env`. Accepted ADRs are not edited ([docs/README.md](../README.md)), so this ADR replaces those passages for the key of the judge.
- On 2026-12-04, the person who requested the change decided: the judge has its own key, with no fallback to the key of the drafts; the local run asks for both keys; `ai-service` refuses a judge key that is equal to the key of the drafts.

## Decision drivers

1. Correctness and safety: the judge still fails closed, and no draft skips the judge ([runtime LLM evaluator design](../design/runtime-llm-evaluator.md)).
2. Reliability: a burst of judge calls does not use the rate limit of the draft calls, and the reverse.
3. Least privilege: each key has one use ([SEC-08](../rules/security-and-privacy.md#data-sent-to-llm-providers), [SEC-13](../rules/security-and-privacy.md#secrets)).
4. Cost of operation: one more secret to create, store, and rotate.

## Considered options

1. One key for drafts and judge (do nothing).
2. An optional judge key that falls back to the key of the drafts.
3. A required judge key, with no fallback, that must differ from the key of the drafts.

## Decision

We will choose option 3.

1. `ai-service` has the required secret setting `judge_gemini_api_key` (`JUDGE_GEMINI_API_KEY`), a `SecretStr` of at least one character ([SEC-10](../rules/security-and-privacy.md#secrets)). The runtime judge sends only this key, and the draft writer sends only `gemini_api_key`. There is no fallback: without the setting, startup stops with `settings.invalid` (ARCH-34).
2. Startup stops with `settings.invalid` naming `judge_gemini_api_key` when its value is equal to `gemini_api_key`. `ai-service` cannot tell whether two different keys belong to the same project, so the operator creates the judge key in another Google Cloud project; only then does the judge get its own rate limit.
3. The judge keeps the model, the temperature of 0, the output limit, and the timeout of its own settings. Only the key changes, so the behavior that the offline evaluation gate measured does not change.
4. On Modal, the Secret `supportiq-ai-service` requires three keys: `GEMINI_API_KEY`, `JUDGE_GEMINI_API_KEY`, and `SERVICE_TOKEN`. `modal_app.py` reads them with `modal.Secret.from_name` with every key required, and never sets a value, a default, or a stand-in for any of them. This replaces the key list of ADR-0030, The Modal function, statement 6.
5. The judge key of a deployment belongs to a Google Cloud project with an active billing account, as ADR-0030, statement 9, requires of the key of the drafts ([SEC-07](../rules/security-and-privacy.md#data-sent-to-llm-providers)).
6. In the local run, each key comes from the user's environment, otherwise from `.local-run/gemini.env`, otherwise from a hidden prompt in a terminal: first the key of the drafts, then the key of the judge, each only when it is missing. An empty answer runs the start without AI and saves nothing. `set-key` asks for both, and an empty answer keeps the saved key. Both `start` and `set-key` stop, and save nothing, when the two keys are equal. A key of the environment is never written to a file. This replaces "The Gemini key is asked once" of the local run design, Summary, decision 3, and the Gemini key section of that design for the key of the judge.
7. The offline evaluation gate starts the candidate with two stand-in keys that differ, and it still never calls a provider ([`candidate_run.py`](../../eval/release/src/supportiq_release/gate/adapters/candidate_run.py)).

## Consequences

### Positive

- A judge call no longer uses the rate limit of the draft calls, when the two keys are in different projects.
- Each key has one use, so a leaked or rotated key affects one client only.

### Negative

- Every environment that runs `ai-service` with AI needs a second key in a second project: the Modal Secret, the local run, and the CI job `local-run-compose-ai`, which uses a second dummy value.
- A `.local-run/gemini.env` of before this change holds only `GEMINI_API_KEY`, so the next start with AI asks for the judge key in a terminal, or stops with `--yes` or without a terminal.
- The deployed `ai-service` does not start until the Modal Secret holds `JUDGE_GEMINI_API_KEY`.

### Follow-ups

- Before the next deploy, add `JUDGE_GEMINI_API_KEY` to the Modal Secret `supportiq-ai-service` ([deploy/README.md](../../deploy/README.md), Modal, step 4).
- When this ADR is accepted, revise the local run design and the release download design to name the key of the judge, following [docs/README.md](../README.md).

## Pros and cons of the options

### One key for drafts and judge

- Good, because there is one secret to manage.
- Bad, because the judge calls and the draft calls use one rate limit, and a rate-limited judge call ends the draft as `llm_unavailable`.

### An optional judge key with a fallback

- Good, because existing setups keep working without a change.
- Bad, because a missing setting silently brings back the shared limit, and nothing shows it.

### A required judge key that must differ

- Good, because a missing or equal key stops startup, so the separation always holds.
- Bad, because every environment needs a second key before `ai-service` starts again.

## Validation

- Unit tests: startup stops without `JUDGE_GEMINI_API_KEY` and with a value equal to `GEMINI_API_KEY`; the judge request carries the judge key and the draft request carries the key of the drafts; the key never appears in the repr of the settings, in the logs, or in telemetry; `modal_app.py` requires the three keys and names none of them outside `SECRET_KEYS`.
- Script tests of the local run: both prompts, a missing judge key, equal keys, a `gemini.env` without the judge key, and `set-key` with one empty answer.
- Revisit when the counts of `llm_unavailable` caused by rate limits do not drop after the second key is in place.
