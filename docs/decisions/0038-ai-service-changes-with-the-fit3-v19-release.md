# ADR-0038: `ai-service` code changes that ship with the `fit3-v19` release

- **Status:** Accepted
- **Date:** 2026-12-02
- **Deciders:** Project lead
- **Related:** [ADR-0036](0036-intent-model-fit3-v19-release.md), [ADR-0030](0030-release-archives-and-the-modal-function-of-ai-service.md), [window voting design](../design/window-voting.md), [runtime LLM-as-a-Judge design](../design/runtime-llm-evaluator.md), [judge alignment design](../design/judge-alignment-and-honest-outcomes.md), [developer observability design](../design/developer-observability.md), [workflow rules](../rules/workflow.md) (WF-01), [data and ML rules](../rules/data-and-ml.md) (DATA-48, DATA-57)

## Context

[ADR-0036](0036-intent-model-fit3-v19-release.md) chose option 1: serve `fit3-v19` in `release-2026-12-01-01` "with no `ai-service` code changes", so that a rollback is only a revert of `eval/releases/pinned-release.txt` (decision driver 4).

The branch `feat/distilbert-fit3-v19-integration` that carries this release also changes `ai-service` code:

1. **Window voting** in `app/intent/` (`window_voting.py`, `preprocessing.py`, `distilbert_model.py`, `model_artifact.py`, `distribution.py`): the classifier scores every window of a long message and pools the windows ([window voting design](../design/window-voting.md)).
2. **The runtime judge** in `app/suggestions/` and `app/drafting/`: every draft that passes the grounding check is evaluated, regenerated once on `fail`, and discarded on a second `fail` or a failed judge call ([runtime LLM-as-a-Judge design](../design/runtime-llm-evaluator.md), [judge alignment design](../design/judge-alignment-and-honest-outcomes.md)).
3. **Developer details**: `ai-service` returns `evaluation` and `pipeline_trace`, and `backend` serves them through `getSuggestionDeveloperDetails` ([developer observability design](../design/developer-observability.md)).

These changes are in code, not in the release archive. Reverting `pinned-release.txt` to `release-2026-11-23-01` does not undo them: the judge runs for every release, with the built-in instructions when a release has no `judge-system.txt` ([judge alignment design, Decisions](../design/judge-alignment-and-honest-outcomes.md#decisions)). The four designs are Draft.

## Decision drivers

1. **Correctness and safety:** every change that can move a metric is measured on the candidate before it is served (DATA-48, DATA-57); the judge fails closed.
2. **Traceability and human control:** what is served matches what the accepted decisions say (WF-01).
3. **Reliability and latency:** the judge and one regeneration stay within the 10-second LLM budget (NFR-07).
4. **Low blast radius and reversibility.**

## Considered options

1. **Keep the three changes with the release, and replace the statement "no `ai-service` code changes" of ADR-0036 with this ADR.**
2. **Split the branch:** ship `fit3-v19` as ADR-0036 decided, and ship window voting and the judge in later pull requests, each after its design is approved and the gate has run with it.
3. **Do nothing:** keep ADR-0036 as it is while the code differs from it.

## Decision

We adopt option 1: window voting, the runtime judge, and the developer details ship in the same pull request as the `fit3-v19` release. Option 3 is not acceptable, because the code would differ from an accepted decision (WF-01). The statements below are normative.

1. This ADR replaces decision driver 4 of ADR-0036 and the words "with no `ai-service` code changes" of its option 1. The rest of ADR-0036 holds.
2. A rollback of the code is a revert of the merge commit and a redeploy; a rollback of the release alone does not turn off window voting or the judge.
3. The code of this pull request is served only with a release whose gate run ran on a commit that holds it, with the judge wired as `serve` wires it (DATA-57). The gate run of `release-2026-12-01-01` ran on `c89a119`, before window voting (`bae0e0d`). That release ID is never used again (ARCH-40), so a new candidate with a new release ID is gated.
4. A candidate carries `judge-system.txt`, so the new candidate uses the prompts `grounded-v5`; its other five assets are those of `release-2026-12-01-01`.

## Consequences

### Positive

- The decisions match the code that is served.

### Negative

- The rollback of ADR-0036 no longer undoes the whole change.

### Follow-ups

- Gate, publish, upload, and pin the new candidate ([ADR-0030](0030-release-archives-and-the-modal-function-of-ai-service.md)).

## Pros and cons of the options

### Option 1: keep the changes with the release

- Good, because the work is already reviewed together and tested together.
- Bad, because a rollback needs a code revert and a redeploy.

### Option 2: split the branch

- Good, because each change has its own rollback and its own gate run.
- Bad, because the branch must be split, and window voting changes the scores that the release was evaluated with.

### Option 3: do nothing

- Bad, because the served code differs from an accepted decision.

## Open questions

None. The gate run that the context asked about is answered by statement 3.
