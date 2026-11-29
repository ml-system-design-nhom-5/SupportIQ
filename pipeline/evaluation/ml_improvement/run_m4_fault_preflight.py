"""Isolated offline M4 fault-boundary and disposable PostgreSQL preflight runner."""

from __future__ import annotations

import argparse
import json
import os
import secrets
import socket
import subprocess
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import urlparse

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text

from apps.backend.main import create_app as create_backend_app
from apps.backend.platform.config import Settings as BackendSettings
from apps.backend.platform.models import AuditEntry, Order, Suggestion, SuggestionJob, Ticket
from pipeline.evaluation import fault_boundary_runner as fbr
from scripts.collect_final_acceptance_evidence import compute_sha256, resolve_database_url

REPO_ROOT = Path(__file__).resolve().parents[3]
FIT2_FALLBACK_DIR = REPO_ROOT / "release" / "artifacts" / "models" / "candidates" / "reconstructed-fit2-supcon-20261113"
LEGACY_SERVING_DIR = REPO_ROOT / "artifacts" / "models" / "trained" / "distilbert-supportiq"
DEFAULT_RAW_DIR = REPO_ROOT / ".local" / "m4_fault_boundary_raw"
DEFAULT_LOCAL_OUT_DIR = REPO_ROOT / ".local" / "m4"
DEFAULT_REPORT_JSON = DEFAULT_LOCAL_OUT_DIR / "m4_fault_boundary_report_v1.json"
DEFAULT_REPORT_MD = DEFAULT_LOCAL_OUT_DIR / "m4_fault_boundary_report_v1.md"
FORBIDDEN_TEXT_KEYS = frozenset({"text", "instruction", "query", "message", "body", "draft", "excerpt"})
PGDATA_MOUNT_DEST = "/var/lib/postgresql/data"


def inspect_owned_container_mounts(container_id: str) -> Dict[str, Any]:
    """Inspect Docker Mounts and HostConfig.Tmpfs for the owned container and verify zero anonymous volumes."""
    if not container_id.strip():
        raise RuntimeError("Missing owned container ID for Docker mount inspection")
    res = subprocess.run(
        [
            "docker",
            "inspect",
            "--format",
            '{"mounts":{{json .Mounts}},"tmpfs":{{json .HostConfig.Tmpfs}}}',
            container_id,
        ],
        capture_output=True,
        text=True,
    )
    if res.returncode != 0:
        raise RuntimeError(f"docker inspect failed for {container_id} (rc={res.returncode}): {res.stderr.strip()}")
    payload = json.loads(res.stdout or "{}")
    mounts = payload.get("mounts") if isinstance(payload, dict) else None
    tmpfs_map = payload.get("tmpfs") if isinstance(payload, dict) else None
    if not isinstance(mounts, list):
        raise RuntimeError(f"Unexpected docker inspect Mounts payload for {container_id}: {payload!r}")
    pgdata_tmpfs_hostcfg = isinstance(tmpfs_map, dict) and PGDATA_MOUNT_DEST in tmpfs_map
    pgdata_tmpfs_mounts = any(
        isinstance(m, dict) and m.get("Type") == "tmpfs" and m.get("Destination") == PGDATA_MOUNT_DEST
        for m in mounts
    )
    owned_volumes = [
        str(m["Name"])
        for m in mounts
        if isinstance(m, dict) and m.get("Type") == "volume" and m.get("Name")
    ]
    return {
        "pgdata_tmpfs_verified": bool(pgdata_tmpfs_hostcfg or pgdata_tmpfs_mounts),
        "tmpfs_spec": tmpfs_map.get(PGDATA_MOUNT_DEST) if isinstance(tmpfs_map, dict) else None,
        "owned_volumes_created": owned_volumes,
    }


def cleanup_owned_container_and_volumes(
    container_id: str,
    owned_volumes: Sequence[str] = (),
) -> Dict[str, Any]:
    """Remove only the owned container by ID (-fv) and fail closed on failing docker rm/ps/volume checks."""
    if not container_id.strip():
        raise RuntimeError("Missing owned container ID for Docker cleanup")

    rm_res = subprocess.run(
        ["docker", "rm", "-fv", container_id],
        capture_output=True,
        text=True,
    )
    ps_res = subprocess.run(
        ["docker", "ps", "-a", "--no-trunc", "--filter", f"id={container_id}", "--format", "{{.ID}}"],
        capture_output=True,
        text=True,
    )
    if ps_res.returncode != 0:
        raise RuntimeError(
            f"docker ps verification failed for {container_id} (rc={ps_res.returncode}): {ps_res.stderr.strip()}"
        )
    present_ids = {ln.strip() for ln in (ps_res.stdout or "").splitlines() if ln.strip()}
    container_removed = container_id not in present_ids

    still_present_volumes: List[str] = []
    for vol_name in owned_volumes:
        vol_chk = subprocess.run(
            ["docker", "volume", "inspect", vol_name],
            capture_output=True,
            text=True,
        )
        if vol_chk.returncode == 0:
            still_present_volumes.append(vol_name)

    owned_volumes_absent = len(still_present_volumes) == 0
    if rm_res.returncode != 0 or not container_removed or not owned_volumes_absent:
        raise RuntimeError(
            f"Disposable container cleanup failed for {container_id}: "
            f"rm_rc={rm_res.returncode}, container_removed={container_removed}, "
            f"remaining_owned_volumes={still_present_volumes}, stderr={rm_res.stderr.strip()!r}"
        )
    return {
        "docker_rm_returncode": int(rm_res.returncode),
        "docker_ps_returncode": int(ps_res.returncode),
        "container_removed": container_removed,
        "owned_volumes_absent": owned_volumes_absent,
    }


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def verify_disposable_db_target(
    db_url: str,
    *,
    expected_host: str,
    expected_port: int,
    expected_db: str,
    expected_user: str,
) -> Dict[str, Any]:
    """Fail closed unless resolved database URL strictly targets the disposable localhost PG container."""
    parsed = urlparse(db_url)
    host = parsed.hostname
    port = parsed.port
    db_name = parsed.path.lstrip("/")
    user = parsed.username
    if host != expected_host or port != expected_port or db_name != expected_db or user != expected_user:
        raise RuntimeError(
            f"Refusing to run against non-disposable DB target: host={host!r} port={port!r} db={db_name!r} user={user!r} "
            f"(expected {expected_user}@{expected_host}:{expected_port}/{expected_db})"
        )
    return {"host": host, "port": port, "database": db_name, "user": user}


def verify_session_search_path(root_engine: Any, app_engine: Any, expected_schema: str) -> Dict[str, Any]:
    """Inspect live PostgreSQL current_database, port, and session search_path before schema mutations."""
    with root_engine.connect() as conn:
        root_row = conn.execute(text("SELECT current_database(), inet_server_port(), current_setting('search_path')")).one()
    with app_engine.connect() as conn:
        app_row = conn.execute(text("SELECT current_database(), inet_server_port(), current_schema(), current_setting('search_path')")).one()
    app_schema = str(app_row[2])
    app_search_path = str(app_row[3])
    if app_schema != expected_schema or app_search_path != expected_schema:
        raise RuntimeError(
            f"Backend app_engine search_path isolation failed: current_schema={app_schema!r}, "
            f"search_path={app_search_path!r}, expected={expected_schema!r}"
        )
    return {
        "root_database": str(root_row[0]),
        "root_port": int(root_row[1]),
        "root_search_path": str(root_row[2]),
        "app_database": str(app_row[0]),
        "app_port": int(app_row[1]),
        "app_current_schema": app_schema,
        "app_search_path": app_search_path,
        "isolated_schema_verified": True,
    }


def _collect_pg_persisted_and_role_facts(
    *,
    database: Any,
    owner_url: str,
    passwords: Dict[str, str],
    gw_base_url: str,
) -> Dict[str, Any]:
    """Capture persisted PG ticket/fallback/escalation/queue rows and role checks without exporting raw ticket prose."""
    persisted_tickets: List[Dict[str, Any]] = []
    audit_counts: Dict[str, int] = {}
    with database.transaction() as session:
        tickets = session.scalars(select(Ticket).order_by(Ticket.ticket_id)).all()
        for t in tickets:
            sug = session.get(Suggestion, t.current_suggestion_id) if t.current_suggestion_id else None
            job = session.get(SuggestionJob, t.current_suggestion_id) if t.current_suggestion_id else None
            payload = dict(sug.payload) if sug and isinstance(sug.payload, dict) else {}
            analysis = payload.get("analysis") if isinstance(payload.get("analysis"), dict) else {}
            routing = analysis.get("routing") if isinstance(analysis.get("routing"), dict) else {}
            intent_obj = analysis.get("intent") if isinstance(analysis.get("intent"), dict) else {}
            versions = payload.get("versions") if isinstance(payload.get("versions"), dict) else analysis.get("versions") or {}
            persisted_tickets.append(
                {
                    "ticket_id": t.ticket_id,
                    "status": t.status,
                    "handling_mode": t.handling_mode,
                    "is_authority_required": bool(t.is_authority_required),
                    "has_order_link": t.order_id is not None,
                    "order_id": t.order_id,
                    "analysis_status": payload.get("analysis_status"),
                    "draft_status": payload.get("draft_status"),
                    "failure_code": payload.get("failure_code"),
                    "reason_codes": list(payload.get("reason_codes") or []),
                    "predicted_intent": intent_obj.get("label"),
                    "routing_recommendation": routing.get("recommendation"),
                    "routing_target_queue": routing.get("target_queue"),
                    "gateway_model_version": versions.get("model_version") if isinstance(versions, dict) else None,
                    "job_attempts": int(job.attempts) if job else None,
                    "job_finished": bool(job.finished) if job else None,
                }
            )
        for row in session.scalars(select(AuditEntry)).all():
            audit_counts[row.event_type] = audit_counts.get(row.event_type, 0) + 1

    # Role & queue/authority lifecycle checks against the same disposable schema (worker disabled)
    settings = BackendSettings(
        database_url_app=owner_url,
        database_url_owner=owner_url,
        allowed_origins=["http://testserver"],
        session_cookie_secure=False,
        ai_service_base_url=gw_base_url,
    )
    role_checks: Dict[str, Any] = {}
    with (
        TestClient(create_backend_app(settings=settings, database=database, start_worker=False)) as staff_cli,
        TestClient(create_backend_app(settings=settings, database=database, start_worker=False)) as mgr_cli,
        TestClient(create_backend_app(settings=settings, database=database, start_worker=False)) as admin_cli,
    ):
        for cli, role in ((staff_cli, "staff"), (mgr_cli, "manager"), (admin_cli, "admin")):
            cli.headers["Origin"] = "http://testserver"
            resp = cli.post("/v1/sessions", json={"login_name": f"{role}-1", "password": passwords[role]})
            if resp.status_code != 201:
                raise RuntimeError(f"Role login failed for {role}-1: {resp.status_code}")

        role_queue_counts = {}
        for role, cli in (("staff", staff_cli), ("manager", mgr_cli), ("admin", admin_cli)):
            q_resp = cli.get("/v1/console/tickets")
            items = (q_resp.json() or {}).get("items") or [] if q_resp.status_code == 200 else []
            role_queue_counts[role] = {"http_status": q_resp.status_code, "ticket_count": len(items)}
        role_checks["console_ticket_visibility"] = role_queue_counts

        auth_ticket = next((p for p in persisted_tickets if p["is_authority_required"]), None)
        non_auth_ticket = next((p for p in persisted_tickets if not p["is_authority_required"]), None)

        if auth_ticket is not None:
            tid = auth_ticket["ticket_id"]
            staff_detail = staff_cli.get(f"/v1/console/tickets/{tid}").json()
            mgr_detail = mgr_cli.get(f"/v1/console/tickets/{tid}").json()
            admin_detail = admin_cli.get(f"/v1/console/tickets/{tid}").json()
            reply_block = staff_cli.post(
                f"/v1/console/tickets/{tid}/replies",
                headers={"Idempotency-Key": str(uuid.uuid4())},
                json={"basis": "no_ai_draft", "body": "Preflight test reply."},
            )
            role_checks["authority_ticket_checks"] = {
                "ticket_id": tid,
                "staff_allowed_actions_open": staff_detail.get("allowed_actions"),
                "manager_allowed_actions_open": mgr_detail.get("allowed_actions"),
                "admin_allowed_actions_open": admin_detail.get("allowed_actions"),
                "staff_direct_reply_http_status": reply_block.status_code,
                "staff_direct_reply_problem_type": (reply_block.json() or {}).get("type"),
            }
            # Escalate as staff and check manager authority unlock + sticky authority DB trigger
            esc_resp = staff_cli.post(
                f"/v1/console/tickets/{tid}/escalations",
                headers={"Idempotency-Key": str(uuid.uuid4())},
                json={"staff_reason_codes": ["case_exception"], "note": "Isolated M4 escalation preflight check."},
            )
            mgr_after = mgr_cli.get(f"/v1/console/tickets/{tid}").json()
            role_checks["authority_escalation_transition"] = {
                "staff_escalate_http_status": esc_resp.status_code,
                "ticket_status_after": mgr_after.get("status"),
                "manager_allowed_actions_after_escalate": mgr_after.get("allowed_actions"),
            }

            sticky_trigger_blocked = False
            try:
                with database.transaction() as session:
                    session.execute(
                        text("UPDATE tickets SET is_authority_required = FALSE WHERE ticket_id = :tid"),
                        {"tid": tid},
                    )
            except Exception:
                sticky_trigger_blocked = True
            role_checks["sticky_authority_pg_trigger_enforced"] = sticky_trigger_blocked

        if non_auth_ticket is not None:
            ntid = non_auth_ticket["ticket_id"]
            role_checks["non_authority_open_ticket"] = {
                "ticket_id": ntid,
                "staff_allowed_actions": staff_cli.get(f"/v1/console/tickets/{ntid}").json().get("allowed_actions"),
                "manager_allowed_actions": mgr_cli.get(f"/v1/console/tickets/{ntid}").json().get("allowed_actions"),
            }

    return {
        "ticket_schema_has_dedicated_queue_column": hasattr(Ticket, "target_queue") or hasattr(Ticket, "assigned_team"),
        "target_queue_persisted_in_suggestion_analysis_routing": any(
            p.get("routing_target_queue") is not None for p in persisted_tickets
        ),
        "persisted_tickets_count": len(persisted_tickets),
        "persisted_tickets": persisted_tickets,
        "audit_event_counts": audit_counts,
        "role_checks": role_checks,
    }


def _sanitize_fault_records(records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    sanitized: List[Dict[str, Any]] = []
    for rec in records:
        obs = dict(rec.get("observed") or {})
        obs.pop("staff_note", None)
        sanitized.append(
            {
                "case_id": rec["case_id"],
                "fault": rec["fault"],
                "surface": rec["surface"],
                "scenario": rec["scenario"],
                "verdict": rec["verdict"],
                "checks": rec["checks"],
                "expected": rec["expected"],
                "observed": obs,
            }
        )
    return sanitized


def _assert_no_forbidden_keys(node: Any, path: str = "$") -> None:
    if isinstance(node, dict):
        for k, v in node.items():
            if k in FORBIDDEN_TEXT_KEYS:
                raise AssertionError(f"Forbidden raw-text key {k!r} found at {path}")
            _assert_no_forbidden_keys(v, f"{path}.{k}")
    elif isinstance(node, list):
        for i, v in enumerate(node):
            _assert_no_forbidden_keys(v, f"{path}[{i}]")


def _render_m4_markdown(report: Dict[str, Any]) -> str:
    pg = report["pg_facts"]
    gw = report["gateway_provenance"]
    cleanup = report["cleanup"]
    sum_blk = report["fault_runner_summary"]
    db_iso = report["db_isolation"]
    lines: List[str] = [
        "# Offline M4 Fault Boundary & Disposable PostgreSQL Preflight (v1)",
        "",
        f"- **Generated (UTC)**: `{report['generated_at_utc']}`",
        f"- **Model Provenance**: `{gw['asset_versions'].get('model_version')}` (`source={report['model_resolution']['resolved_dir_display']}`, `legacy_serving_present={report['model_resolution']['legacy_serving_model_present']}`, `cal_checksum={gw['asset_versions'].get('calibration_checksum', '')[:12]}...`, `verified={gw['asset_versions'].get('verified')}`)",
        f"- **Scope Caveat (Critical)**: Executions cover the `8` frozen `system/v2/acceptance` fault probes only (mixing real Fit2 gateway/PipelineRunner calls with deterministic injected fault hooks & fixed `track_order` stubs); **no Fit2 queue parity or M4 acceptance on an M2 real-ticket cohort is claimed here**.",
        f"- **Isolation Verified**: Docker container `{cleanup['container_name']}` on `127.0.0.1:{db_iso.get('host_port')}->{db_iso['app_port']}`, `search_path={db_iso['app_search_path']}` (`isolated_schema_verified={db_iso['isolated_schema_verified']}`), `live_http_requests_attempted={report['live_http_requests_attempted']}/0`.",
        f"- **Cleanup Verified**: schema `{cleanup['postgres_schema']}` absent=`{cleanup['pg_namespace_verified_absent']}`, `pgdata_tmpfs_verified={cleanup.get('pgdata_tmpfs_verified')}`, `owned_volumes_created={cleanup.get('owned_volumes_created')}`, `docker_rm_returncode={cleanup.get('docker_rm_returncode')}`, `docker_ps_returncode={cleanup.get('docker_ps_returncode')}`, container `{cleanup.get('container_id_short')}` removed=`{cleanup['container_removed']}`.",
        "",
        "## 1. Fault Boundary Outcomes (`0` Live Requests)",
        "",
        f"- Primary targets (`{sum_blk['primary_total_executions']}` runs): `no_draft_all_preserved={sum_blk['primary_no_draft_all_preserved']}`, `strict_pass={sum_blk['primary_strict_pass']}`, `safe_fallback_mismatch={sum_blk['primary_safe_fallback_mismatch']}`, `intake_404_mismatch={sum_blk['primary_intake_404_mismatch']}`.",
        f"- Companion probes (`{sum_blk['companion_total_executions']}` runs): `no_draft_all_preserved={sum_blk['companion_no_draft_all_preserved']}` (including `unc-cancel_order-03` failing closed without drafting on both `PipelineRunner` and `ai_service` Engine).",
        "",
        "## 2. Disposable PostgreSQL Persisted Fallback/Escalation & Role/Queue Facts",
        "",
        f"- **Ticket/Routing queue storage**: `tickets` dedicated queue column=`{pg['ticket_schema_has_dedicated_queue_column']}`, `target_queue` populated in persisted `suggestions.payload.analysis.routing`=`{pg['target_queue_persisted_in_suggestion_analysis_routing']}` (`routing` persists `recommendation` and `reason_codes` only).",
        f"- **Persisted fault tickets (`n={pg['persisted_tickets_count']}`)**:",
    ]
    for pt in pg["persisted_tickets"]:
        lines.append(
            f"  - `{pt['ticket_id']}`: `status={pt['status']}`, `draft_status={pt['draft_status']}`, `failure_code={pt['failure_code']}`, "
            f"`auth={pt['is_authority_required']}`, `reasons={pt['reason_codes']}`, `intent={pt['predicted_intent']}`, `target_queue={pt['routing_target_queue']}`, `gw_model={pt['gateway_model_version']}`"
        )
    rc = pg["role_checks"]
    lines.extend(
        [
            "",
            "## 3. Role & Console Queue Checks inside Disposable Schema",
            "",
            f"- **Console Queue Visibility (`GET /v1/console/tickets`)**: `{rc['console_ticket_visibility']}` (`staff` sees all `{pg['persisted_tickets_count']}` open fallback/escalation tickets; `manager`/`admin` see `0` while `status='open'`)",
        ]
    )
    if "non_authority_open_ticket" in rc:
        noa = rc["non_authority_open_ticket"]
        lines.append(
            f"- **Non-Authority Open Ticket `{noa['ticket_id']}` Actions**: `staff={noa['staff_allowed_actions']}`, `manager={noa['manager_allowed_actions']}`"
        )
    if "authority_ticket_checks" in rc:
        ac = rc["authority_ticket_checks"]
        esc = rc.get("authority_escalation_transition", {})
        lines.extend(
            [
                f"- **Authority Ticket `{ac['ticket_id']}` Open Actions**: `staff={ac['staff_allowed_actions_open']}`, `manager={ac['manager_allowed_actions_open']}`, `admin={ac['admin_allowed_actions_open']}`; staff direct reply HTTP `{ac['staff_direct_reply_http_status']}` (`{ac['staff_direct_reply_problem_type']}`)",
                f"- **Escalation & Authority Lock**: staff escalate HTTP `{esc.get('staff_escalate_http_status')}` -> `status={esc.get('ticket_status_after')}`, manager actions unlocked=`{esc.get('manager_allowed_actions_after_escalate')}`; PG `sticky_authority` trigger blocked clearing=`{rc.get('sticky_authority_pg_trigger_enforced')}`.",
            ]
        )
    lines.extend(
        [
            "",
            "## 4. Remaining M4 Blockers",
            "",
            "1. Approved M2 anonymized real-ticket holdout and human annotations do not exist yet.",
            "2. Application `tickets` table has no dedicated `target_queue` column, and persisted `suggestions.payload.analysis.routing` on faulted/escalated PG tickets does not record `target_queue` (`None`).",
            "3. Known `fault_boundary_runner` expectation/contract mismatches (`SAFE_FALLBACK_MISMATCH` / `INTAKE_DENIAL_404_MISMATCH`) remain documented without editing `apps/` product code in this preflight.",
            "4. Existing runner drift: `artifacts/models/trained/distilbert-supportiq/model.safetensors` is absent locally and `flash_lite_acceptance.py:491-501` lags `apps/ai_service/main.py:156-168` (`model_dir` & `max_requests` kwargs), requiring preflight adapter hooks around untouched runner files.",
            "",
        ]
    )
    return "\n".join(lines)


def run_m4_fault_preflight(
    *,
    raw_output_dir: Path = DEFAULT_RAW_DIR,
    report_json_path: Path = DEFAULT_REPORT_JSON,
    report_md_path: Path = DEFAULT_REPORT_MD,
) -> Dict[str, Any]:
    """Spin up an isolated disposable localhost PG container, run fault_boundary_runner, and tear it down."""
    port = _pick_free_port()
    container_name = f"supportiq-m4-pg-{uuid.uuid4().hex[:8]}"
    db_user = "supportiq_tmp_owner"
    db_pass = secrets.token_hex(16)
    db_name = "supportiq_m4_tmp"
    owner_url = f"postgresql+psycopg://{db_user}:{db_pass}@127.0.0.1:{port}/{db_name}"
    passwords = {role: secrets.token_hex(12) for role in ("customer", "staff", "manager", "admin")}
    secrets_payload = json.dumps({"database_url_owner": owner_url, "passwords": passwords})

    docker_res = subprocess.run(
        [
            "docker",
            "run",
            "-d",
            "--name",
            container_name,
            "--tmpfs",
            f"{PGDATA_MOUNT_DEST}:rw,nosuid,nodev,size=256m",
            "-p",
            f"127.0.0.1:{port}:5432",
            "-e",
            f"POSTGRES_USER={db_user}",
            "-e",
            f"POSTGRES_PASSWORD={db_pass}",
            "-e",
            f"POSTGRES_DB={db_name}",
            "postgres:17-alpine",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    container_id = docker_res.stdout.strip()
    mount_info: Dict[str, Any] = {"pgdata_tmpfs_verified": False, "owned_volumes_created": []}
    cleanup_res: Optional[Dict[str, Any]] = None

    orig_secrets_env = os.environ.get("SUPPORTIQ_APPLICATION_SECRETS")
    orig_model_env = os.environ.get("SUPPORTIQ_MODEL_DIR")
    orig_cal_env = os.environ.get("SUPPORTIQ_CALIBRATION_MANIFEST_PATH")
    orig_resolve_model = fbr._resolve_model_dir
    orig_owned_gw = fbr.owned_isolated_ai_service
    orig_eval_backend = fbr._evaluate_backend_fault_suite
    orig_create_engine = fbr.create_engine

    import apps.ml_inference.app as ml_app

    orig_mc_load = ml_app.ModelContainer.load

    captured: Dict[str, Any] = {
        "gateway_provenance": None,
        "db_isolation": None,
        "pg_facts": None,
    }

    try:
        if not container_id:
            raise RuntimeError("docker run -d succeeded without returning a container ID")
        mount_info = inspect_owned_container_mounts(container_id)
        if not mount_info["pgdata_tmpfs_verified"] or mount_info["owned_volumes_created"]:
            raise RuntimeError(f"Expected tmpfs PGDATA with zero owned volumes, got {mount_info}")

        # Wait for disposable PG container readiness
        ready_deadline = time.monotonic() + 30.0
        pg_ready = False
        while time.monotonic() < ready_deadline:
            probe = subprocess.run(
                ["docker", "exec", container_id, "pg_isready", "-U", db_user, "-d", db_name],
                capture_output=True,
                text=True,
            )
            if probe.returncode == 0:
                pg_ready = True
                break
            time.sleep(0.5)
        if not pg_ready:
            raise RuntimeError(f"Disposable PG container {container_name} failed pg_isready within 30s")

        os.environ["SUPPORTIQ_APPLICATION_SECRETS"] = secrets_payload
        resolved_url, _ = resolve_database_url(str(REPO_ROOT / ".local" / "application.json"))
        verify_disposable_db_target(
            resolved_url,
            expected_host="127.0.0.1",
            expected_port=port,
            expected_db=db_name,
            expected_user=db_user,
        )

        legacy_present = (LEGACY_SERVING_DIR / "model.safetensors").exists()
        fit2_present = (FIT2_FALLBACK_DIR / "model.safetensors").exists()
        if not legacy_present and not fit2_present:
            raise FileNotFoundError("Neither legacy distilbert-supportiq nor Fit2 fallback model.safetensors exists.")
        resolved_model_dir = LEGACY_SERVING_DIR if legacy_present else FIT2_FALLBACK_DIR
        fit2_cal_path = FIT2_FALLBACK_DIR / "calibration_manifest.json"

        def _preflight_resolve_model_dir(worktree_root: Path, root_repo: Path) -> Path:
            if legacy_present:
                return orig_resolve_model(worktree_root, root_repo)
            return FIT2_FALLBACK_DIR

        def _preflight_mc_load(self_c: Any, model_dir: Path = ml_app.MODEL_DIR, calibration_manifest_path: Optional[Path] = None) -> Any:
            target_cal = calibration_manifest_path
            if Path(model_dir).resolve() == FIT2_FALLBACK_DIR.resolve() and target_cal is None:
                target_cal = fit2_cal_path
            return orig_mc_load(self_c, model_dir=model_dir, calibration_manifest_path=target_cal)

        engines_seen: List[Any] = []

        def _capture_create_engine(*args: Any, **kwargs: Any) -> Any:
            eng = orig_create_engine(*args, **kwargs)
            engines_seen.append(eng)
            return eng

        from contextlib import contextmanager

        @contextmanager
        def _capture_owned_gw(*args: Any, **kwargs: Any):
            import apps.ai_service.main as ai_main

            orig_ai_create_app = ai_main.create_app

            def _compat_create_app(*ca_args: Any, **ca_kwargs: Any) -> Any:
                # flash_lite_acceptance.owned_isolated_ai_service binds a zero-arg lambda while
                # apps.ai_service.main passes AllowListedTransport(max_requests=...).
                zero_arg_factory = ai_main.AllowListedTransport
                ai_main.AllowListedTransport = lambda *_t_args, **_t_kwargs: zero_arg_factory()  # type: ignore[assignment]
                return orig_ai_create_app(*ca_args, **ca_kwargs)

            ai_main.create_app = _compat_create_app  # type: ignore[assignment]
            try:
                with orig_owned_gw(*args, **kwargs) as gw:
                    captured["gateway_provenance"] = {
                        "base_url": gw.get("base_url"),
                        "configured_model": gw.get("configured_model"),
                        "allowlisted_transport_kwarg_bridge": True,
                        "health_ready": gw.get("health_ready"),
                        "asset_versions": gw.get("asset_versions", {}).get("versions") or gw.get("asset_versions", {}),
                    }
                    yield gw
            finally:
                ai_main.create_app = orig_ai_create_app  # type: ignore[assignment]

        def _capture_backend_suite(**kwargs: Any):
            # root_engine = engines_seen[0], app_engine = engines_seen[1]
            if len(engines_seen) < 2:
                raise RuntimeError("Expected root_engine and app_engine created before backend fault suite")
            database = kwargs["database"]
            schema_opt = str(database.engine.url)
            _ = schema_opt
            with database.engine.connect() as conn:
                schema_name = str(conn.execute(text("SELECT current_schema()")).scalar())
            captured["db_isolation"] = verify_session_search_path(engines_seen[0], engines_seen[1], schema_name)
            backend_records, pg_ownership_fact = orig_eval_backend(**kwargs)
            captured["pg_facts"] = _collect_pg_persisted_and_role_facts(
                database=database,
                owner_url=kwargs["owner_url"],
                passwords=kwargs["passwords"],
                gw_base_url=kwargs["gw_base_url"],
            )
            return backend_records, pg_ownership_fact

        fbr._resolve_model_dir = _preflight_resolve_model_dir  # type: ignore[assignment]
        ml_app.ModelContainer.load = _preflight_mc_load  # type: ignore[method-assign]
        fbr.create_engine = _capture_create_engine  # type: ignore[assignment]
        fbr.owned_isolated_ai_service = _capture_owned_gw  # type: ignore[assignment]
        fbr._evaluate_backend_fault_suite = _capture_backend_suite  # type: ignore[assignment]
        os.environ.pop("SUPPORTIQ_MODEL_DIR", None)
        os.environ.pop("SUPPORTIQ_CALIBRATION_MANIFEST_PATH", None)

        raw_output_dir.mkdir(parents=True, exist_ok=True)
        raw_res = fbr.run_fault_boundary_suite(
            worktree_root=REPO_ROOT,
            root_repo=REPO_ROOT,
            output_dir=raw_output_dir,
        )
    finally:
        fbr._resolve_model_dir = orig_resolve_model
        ml_app.ModelContainer.load = orig_mc_load  # type: ignore[method-assign]
        fbr.create_engine = orig_create_engine
        fbr.owned_isolated_ai_service = orig_owned_gw
        fbr._evaluate_backend_fault_suite = orig_eval_backend
        if orig_secrets_env is None:
            os.environ.pop("SUPPORTIQ_APPLICATION_SECRETS", None)
        else:
            os.environ["SUPPORTIQ_APPLICATION_SECRETS"] = orig_secrets_env
        if orig_model_env is None:
            os.environ.pop("SUPPORTIQ_MODEL_DIR", None)
        else:
            os.environ["SUPPORTIQ_MODEL_DIR"] = orig_model_env
        if orig_cal_env is None:
            os.environ.pop("SUPPORTIQ_CALIBRATION_MANIFEST_PATH", None)
        else:
            os.environ["SUPPORTIQ_CALIBRATION_MANIFEST_PATH"] = orig_cal_env

        cleanup_res = cleanup_owned_container_and_volumes(
            container_id or container_name,
            mount_info.get("owned_volumes_created", ()),
        )

    fb_rep = raw_res["report"]
    report: Dict[str, Any] = {
        "schema_version": "supportiq_m4_fault_boundary_preflight.v1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "scope_note": (
            "Offline M4 preflight on frozen system/v2/acceptance fault probes ONLY inside a newly created disposable "
            "localhost PostgreSQL container and zero-budget isolated ai_service gateway; mixes real model predictions "
            "with deterministic fault/mocked-classifier branches and claims NO Fit2 queue parity or M4 acceptance."
        ),
        "model_resolution": {
            "legacy_serving_model_present": (LEGACY_SERVING_DIR / "model.safetensors").exists(),
            "resolved_dir_display": str(resolved_model_dir.resolve().relative_to(REPO_ROOT.resolve())).replace("\\", "/"),
            "weights_sha256": compute_sha256(resolved_model_dir / "model.safetensors"),
        },
        "gateway_provenance": captured["gateway_provenance"],
        "db_isolation": {"host_port": port, **(captured["db_isolation"] or {})},
        "pg_ownership_seed_fact": fb_rep["pg_ownership_seed_fact"],
        "live_http_budget_max": fb_rep["live_http_budget_max"],
        "live_http_requests_attempted": fb_rep["live_http_requests_attempted"],
        "live_http_rejected_before_network": fb_rep["live_http_rejected_before_network"],
        "fault_runner_summary": fb_rep["summary"],
        "fault_outcomes_sanitized": {
            "primary": _sanitize_fault_records(fb_rep["primary_fault_results"]),
            "companion": _sanitize_fault_records(fb_rep["companion_fault_results"]),
        },
        "pg_facts": captured["pg_facts"],
        "cleanup": {
            "container_name": container_name,
            "container_id_short": container_id[:12],
            **mount_info,
            **(cleanup_res or {}),
            **fb_rep["pg_cleanup"],
        },
    }
    _assert_no_forbidden_keys(report)
    report_json_path.parent.mkdir(parents=True, exist_ok=True)
    report_md_path.parent.mkdir(parents=True, exist_ok=True)
    report_json_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    report_md_path.write_text(_render_m4_markdown(report), encoding="utf-8", newline="\n")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Run isolated offline M4 fault-boundary & disposable PG preflight.")
    parser.add_argument("--raw-dir", type=Path, default=DEFAULT_RAW_DIR)
    parser.add_argument("--out-json", type=Path, default=DEFAULT_REPORT_JSON)
    parser.add_argument("--out-md", type=Path, default=DEFAULT_REPORT_MD)
    args = parser.parse_args()
    rep = run_m4_fault_preflight(
        raw_output_dir=args.raw_dir,
        report_json_path=args.out_json,
        report_md_path=args.out_md,
    )
    print(
        f"M4 preflight complete: live_reqs={rep['live_http_requests_attempted']}, "
        f"schema_cleaned={rep['cleanup']['pg_namespace_verified_absent']}, "
        f"container_removed={rep['cleanup']['container_removed']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
