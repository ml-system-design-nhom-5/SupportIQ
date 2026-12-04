# Superseded research experiment

Kept only to reproduce the earlier results. Nothing here is the active implementation: that is `ai-service/app/intent/domain/context_masking/`, evaluated by `eval/context_masking/`. The frozen set in `frozen_dataset/` is still in use.

The reports here state 0 mask-stage semantic failures for `conservative_discourse`, `head_tail_guarded`, and `bge_clause_hybrid`. That is not a measurement: `audit_semantic_preservation` in `evaluate.py` audits only `context_masking` and `adaptive_context_masking`. With the audit on, the `conservative_discourse` prototype fails in 12 of 240 messages.
