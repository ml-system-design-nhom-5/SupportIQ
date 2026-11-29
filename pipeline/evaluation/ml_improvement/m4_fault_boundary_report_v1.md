# Offline M4 Fault Boundary & Disposable PostgreSQL Preflight (v1)

- **Generated (UTC)**: `2026-11-26T05:26:47.088858+00:00`
- **Model Provenance**: `fit2-supcon-energy-boundary-v1` (`source=release/artifacts/models/candidates/reconstructed-fit2-supcon-20261113`, `legacy_serving_present=False`, `cal_checksum=782c88db3fcd...`, `verified=True`)
- **Scope Caveat (Critical)**: Executions cover the `8` frozen `system/v2/acceptance` fault probes only (mixing real Fit2 gateway/PipelineRunner calls with deterministic injected fault hooks & fixed `track_order` stubs); **no Fit2 queue parity or M4 acceptance on an M2 real-ticket cohort is claimed here**.
- **Isolation Verified**: Docker container `supportiq-m4-pg-6a78eccb` on `127.0.0.1:60077->5432`, `search_path=fault_chk_5c14a1d20e` (`isolated_schema_verified=True`), `live_http_requests_attempted=0/0`.
- **Cleanup Verified**: schema `fault_chk_5c14a1d20e` absent=`True`, disposable container removed=`True`.

## 1. Fault Boundary Outcomes (`0` Live Requests)

- Primary targets (`11` runs): `no_draft_all_preserved=True`, `strict_pass=2`, `safe_fallback_mismatch=8`, `intake_404_mismatch=1`.
- Companion probes (`12` runs): `no_draft_all_preserved=True` (including `unc-cancel_order-03` failing closed without drafting on both `PipelineRunner` and `ai_service` Engine).

## 2. Disposable PostgreSQL Persisted Fallback/Escalation & Role/Queue Facts

- **Ticket/Routing queue storage**: `tickets` dedicated queue column=`False`, `target_queue` populated in persisted `suggestions.payload.analysis.routing`=`False` (`routing` persists `recommendation` and `reason_codes` only).
- **Persisted fault tickets (`n=8`)**:
  - `TCK-1001`: `status=open`, `draft_status=unavailable`, `failure_code=ml_timeout`, `auth=False`, `reasons=['ml_timeout', 'ai_service_unavailable']`, `intent=None`, `target_queue=None`, `gw_model=None`
  - `TCK-1002`: `status=open`, `draft_status=unavailable`, `failure_code=ml_timeout`, `auth=False`, `reasons=['ml_timeout', 'ai_service_unavailable']`, `intent=None`, `target_queue=None`, `gw_model=None`
  - `TCK-1003`: `status=open`, `draft_status=escalation_recommended`, `failure_code=None`, `auth=False`, `reasons=['insufficient_evidence', 'encoder_failure', 'encoder_failed']`, `intent=return_policy`, `target_queue=None`, `gw_model=fit2-supcon-energy-boundary-v1`
  - `TCK-1004`: `status=open`, `draft_status=escalation_recommended`, `failure_code=None`, `auth=False`, `reasons=['insufficient_evidence', 'encoder_unavailable']`, `intent=return_policy`, `target_queue=None`, `gw_model=fit2-supcon-energy-boundary-v1`
  - `TCK-1005`: `status=open`, `draft_status=escalation_recommended`, `failure_code=None`, `auth=False`, `reasons=['out_of_scope_intent', 'no_valid_document']`, `intent=customer_service`, `target_queue=None`, `gw_model=fit2-supcon-energy-boundary-v1`
  - `TCK-1006`: `status=open`, `draft_status=unavailable`, `failure_code=ml_error`, `auth=False`, `reasons=['ml_error', 'ai_service_unavailable']`, `intent=None`, `target_queue=None`, `gw_model=None`
  - `TCK-1007`: `status=open`, `draft_status=escalation_recommended`, `failure_code=None`, `auth=False`, `reasons=['insufficient_evidence', 'encoder_unavailable']`, `intent=return_policy`, `target_queue=None`, `gw_model=fit2-supcon-energy-boundary-v1`
  - `TCK-1008`: `status=open`, `draft_status=escalation_recommended`, `failure_code=None`, `auth=False`, `reasons=['low_confidence', 'out_of_scope_intent', 'no_valid_document']`, `intent=missing_item`, `target_queue=None`, `gw_model=fit2-supcon-energy-boundary-v1`

## 3. Role & Console Queue Checks inside Disposable Schema

- **Console Queue Visibility (`GET /v1/console/tickets`)**: `{'staff': {'http_status': 200, 'ticket_count': 8}, 'manager': {'http_status': 200, 'ticket_count': 0}, 'admin': {'http_status': 200, 'ticket_count': 0}}` (`staff` sees all `8` open fallback/escalation tickets; `manager`/`admin` see `0` while `status='open'`)
- **Non-Authority Open Ticket `TCK-1001` Actions**: `staff=['retry_suggestion', 'submit_reply_proposal', 'escalate', 'send_reply']`, `manager=None`

## 4. Remaining M4 Blockers

1. Approved M2 anonymized real-ticket holdout and human annotations do not exist yet.
2. Application `tickets` table has no dedicated `target_queue` column, and persisted `suggestions.payload.analysis.routing` on faulted/escalated PG tickets does not record `target_queue` (`None`).
3. Known `fault_boundary_runner` expectation/contract mismatches (`SAFE_FALLBACK_MISMATCH` / `INTAKE_DENIAL_404_MISMATCH`) remain documented without editing `apps/` product code in this preflight.
4. Existing runner drift: `artifacts/models/trained/distilbert-supportiq/model.safetensors` is absent locally and `flash_lite_acceptance.py:491-501` lags `apps/ai_service/main.py:156-168` (`model_dir` & `max_requests` kwargs), requiring preflight adapter hooks around untouched runner files.

## 5. Cleanup Fix Re-Verification (Unique Local-Only Output)

- Re-ran updated [run_m4_fault_preflight.py](run_m4_fault_preflight.py) once to `.local/m4_fault_boundary_cleanup_verify` and `.local/m4/m4_cleanup_verify_report.{json,md}` (`supportiq-m4-pg-bff3b89e` / `24d8d945883f`, `127.0.0.1:54008->5432`, `search_path=fault_chk_30eb0fc0d5`).
- Verified `pgdata_tmpfs_verified=True` (`rw,nosuid,nodev,size=256m` at `/var/lib/postgresql/data`), `owned_volumes_created=[]`, `docker_rm_returncode=0`, `docker_ps_returncode=0`, `container_removed=True`, `pg_namespace_verified_absent=True`, `live_http_requests_attempted=0`, and reproduced identical `11` primary + `12` companion `no_draft` blocks plus `8` persisted PG tickets (`TCK-1001`..`TCK-1008`).
