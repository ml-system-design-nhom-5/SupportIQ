# Design: Judge alignment and honest no-draft outcomes

- **Status:** Approved
- **Owner:** SupportIQ maintainers
- **Reviewers:** Contracts gatekeeper, ML maintainers, security reviewer (SEC-35, for the prompt)
- **Last reviewed:** 2026-12-03
- **Related:** FR-03, FR-06, ESC-03, ESC-05, [DATA-38, DATA-57](../rules/data-and-ml.md), [SEC-35](../rules/security-and-privacy.md#security-review), [ADR-0014](../decisions/0014-citations-to-order-context.md), [runtime LLM-as-a-Judge design](runtime-llm-evaluator.md), [developer observability design](developer-observability.md)

## Summary

A local end-to-end run on 2026-12-02 showed that drafts for requests that need authority rarely reach staff, and that Developer Details reports the wrong reason. The writer follows `drafting-requires-authority.txt` and writes supporting information for a manager, while the judge uses its built-in instructions, which grade every draft as a reply to the customer, and rejects the draft. The rejection is then reported as `grounding_failed` with the trace text "Draft citation check failed", although the citation check passed. Separately, the citation check rejects a grouped citation such as `[S2, S3]`. This design aligns the judge with the writer, reports a judge rejection as its own reason code, and accepts grouped citations.

## Goals and non-goals

### Goals

- The judge evaluates a draft against the same role that the writer was given: a reply to the customer, or supporting information for a manager when authority is required.
- A no-draft outcome names its real cause in the reason code, the event, and the trace.
- A grouped citation of known sources passes the citation check exactly as the same citations written one per bracket.

### Non-goals

- New KB content, such as a policy for faulty products. That is a team decision.
- Changing the judge thresholds, the regeneration limit, or the critical gates.
- Changing routing, Window Voting, or the intent model.

## Background

Replays of one message (a refund request for a faulty jacket, intent `request_refund`, with the order facts of the ticket) inside the local `ai-service`, 16 runs:

| Outcome | Runs |
|---|---|
| `draft_ready`, judge `PASS` | 4 |
| Judge `FAIL` twice, reported as `grounding_failed` | 6 |
| Judge found the sources insufficient, `no_valid_document` | 4 |
| Citation check failed on `[S2, S3, S4, S5]` | 1 |
| LLM call failed, `llm_unavailable` | 1 |

The judge issues included "Draft is written as an internal note instead of responding to the customer." The release `release-2026-12-01-01` holds no `judge-system.txt`, so `prompt_files.py` falls back to `DEFAULT_JUDGE_SYSTEM_INSTRUCTIONS`. In `release_pipeline.py`, the outcome after a final judge rejection uses `GROUNDING_FAILED`, and `trace_builder.py` marks `grounding_validation` as `FAILED` whenever a reply exists without a checked draft. `grounding.py` matches citations with `\[(S\d+)\]` only.

## Design

### Components and responsibilities

| Component | Change |
|---|---|
| `ai-service/prompts/` | A new prompt version adds `judge-system.txt`. It states that when `requires_authority` is true the draft is supporting information for a manager, and it must be judged on accuracy, citations, and the absence of decisions or promises, not on addressing the customer. |
| `eval/release` | The prompts asset accepts and requires `judge-system.txt`, so a release always carries the judge instructions it was evaluated with. The gate wires a judge into every candidate, as `serve` does; it fails closed and calls no provider, so the verdicts of the judge are measured apart from the gate. |
| `ai-service` `drafting` | `prompt_files.py` reads `judge-system.txt`. A release published before this change uses the built-in instructions, which are the text of `grounded-v5/judge-system.txt`; a unit test keeps the two equal, so every release is judged with the aligned instructions. The judge runs for every release; no setting or release asset turns it off. |
| `ai-service` `suggestions` | A final judge rejection returns the new reason code `judge_rejected`. The trace marks `grounding_validation` as `SUCCESS` when the check passed, and `llm_judge` and `critical_gates` with the real verdict. `grounding_validation` is `FAILED` only when `check_placeholders` or `check_grounding` raised. |
| `ai-service` `grounding.py` | Citations are parsed from `[S1]` and from a grouped form `[S1, S2]` (comma and optional spaces). Every other check stays the same: a segment without a citation never states an amount, a period, or a term of refunds, returns, fees, or warranties, whatever greeting it starts with. An amount with zero cents, `$25.00`, may be stated as `$25`, but never matches a longer amount such as `$25.50`. |
| `contracts/` | `AiReasonCode` gains `judge_rejected` and `judge_flagged`; examples and both generated model sets follow. `backend` lists both codes, and a unit test keeps its reason codes equal to those of the contracts. |
| `backend`, `frontend` | Regenerated models; the reason code is shown with a label. No behavior change. |

### Flow

```mermaid
sequenceDiagram
    participant P as release pipeline
    participant W as Gemini writer
    participant G as citation check
    participant J as Gemini judge
    P->>W: draft request (requires_authority, sources)
    alt LLM call fails
        W-->>P: error
        P-->>P: no draft, llm_unavailable
    else draft written
        W-->>P: draft
        P->>G: check_placeholders, check_grounding (single or grouped citations)
        alt check fails
            G-->>P: DraftCheckError
            P-->>P: no draft, grounding_failed, trace grounding FAILED
        else check passes
            P->>J: draft + requires_authority, judge-system.txt
            alt PASS
                J-->>P: verdict
                P-->>P: draft_ready
            else insufficient sources
                J-->>P: insufficiency
                P-->>P: abstained, no_valid_document
            else FAIL after one regeneration
                J-->>P: verdict
                P-->>P: no draft, judge_rejected, trace grounding SUCCESS, judge FAIL
            end
        end
    end
```

### Data and contracts

- `AiReasonCode` adds `judge_rejected`: "The runtime judge rejected the draft after its regeneration." The draft status stays `llm_unavailable`, so no status enum changes. This is an additive enum change, and the contract version gets a minor bump with a changelog entry (CON-01).
- Stored drafts with `grounding_failed` keep it; nothing is rewritten.
- No migration.

### Errors and guardrails

| Failure | Behavior | Test |
|---|---|---|
| Judge rejects after regeneration | `llm_unavailable` with `judge_rejected`; no draft is shown (FR-03) | Pipeline unit test |
| Citation check fails | Unchanged: `grounding_failed` | Existing tests |
| Grouped citation names an unknown source | `grounding_failed`, as for a single unknown citation | Grounding unit test |
| Grouped citation of order facts whose values are not stated | `grounding_failed`, as today | Grounding unit test |
| Release without `judge-system.txt` | Releases published before this change use the built-in default; new candidates are refused by the release tool | Release tool and prompt file tests |
| Judge prompt lets an authority draft promise a refund | The critical policy gate still rejects it; the prompt asks for that check explicitly | Prompt evaluation in the gate (DATA-57) |

No path sends a reply or performs a transaction (FR-04, FR-06); every draft still needs a staff action.

## Alternatives considered

1. **Let the writer address the customer for authority requests.** Rejected: ESC-03 and the writer prompt require supporting information without decisions, and changing that is a product decision.
2. **Skip the judge when authority is required.** Rejected: those drafts carry the highest risk, so they need the judge most.
3. **Only tell the writer to cite one source per bracket.** Rejected as the only measure: the model still groups citations sometimes, and a correct grouped citation is not a grounding defect.

## Testing and evaluation

- Unit tests: grouped citation parsing; the `judge_rejected` outcome, event, and trace; trace labels per outcome; `prompt_files.py` reading `judge-system.txt`.
- Contract check and the example of a `judge_rejected` outcome, parsed by the `backend` models.
- Release gate (DATA-57) on a candidate with the new prompt version, compared with `release-2026-12-01-01`: share of `draft_ready` among requests that need authority, judge pass rate, and critical violations, which must not rise.
- The local end-to-end replay of the message above, 16 runs, as a smoke test.

## Observability

- `draft.judge_rejected` replaces `grounding.check_failed` for a final judge rejection, with the reason code, `llm_ms`, and the token counts, never text (LOG-29).
- The trace shows the real stage that stopped the draft.

## Security and privacy

- The judge prompt is a prompt change and needs the two approvals of SEC-35 (DATA-38). It holds no policy and no company name.
- No new data leaves `backend`; the judge already receives the masked message and the draft.

## Rollout

1. Contract: add `judge_rejected`, examples, changelog; regenerate models.
2. `ai-service`: reason code, event, trace labels, grouped citations, reading `judge-system.txt`.
3. Prompt version with `judge-system.txt`; release tool requires it.
4. Publish a candidate release and pass the gate.

Rollback: revert the code commits. Rolling back the pinned release does not turn the judge off, because a release without the judge prompt uses the built-in instructions.

## Decisions

1. **The judge runs for every release.** A release without `judge-system.txt` is judged with the built-in instructions, which equal those of `grounded-v5`; there is no setting that turns the judge off. Decided on 2026-12-02 by the project lead.
2. **The grounding check has no greeting exception.** A greeting or a closing passes without a citation only within `GROUNDING_UNCITED_SEGMENT_MAX_CHARS` and without a commitment, as on `main`. Decided on 2026-12-02 by the project lead.

## Open questions

1. Should an authority draft that the judge rejects be shown to staff with the judge issues instead of being dropped? This design keeps it dropped (FR-03).
2. Does `judge_rejected` need its own label in the staff console, or only in Developer Details?
