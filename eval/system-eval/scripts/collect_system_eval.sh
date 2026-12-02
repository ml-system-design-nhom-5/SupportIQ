#!/usr/bin/env bash
# Collect authentic specialized-tool outputs and invoke `supportiq-system-eval`.
#
# Runs non-live static/security/unit/Playwright checks by default; pass `--live`
# against an already-started local stack (e.g. `deploy/local/local-run.sh start`)
# to measure NFR-08 (max 50 VUs), NFR-10 (~20 real LLM calls), and DB guardrails.
#
# Never reads `.env`, `.local-run/secrets.env`, or `.local-run/gemini.env` (SEC-01).
set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
REPO_ROOT=$(cd "$SCRIPT_DIR/../../.." && pwd)

OUT_DIR="${EVAL_OUT_DIR:-/tmp/supportiq-system-eval}"
GATE_RUN="$REPO_ROOT/eval/releases/release-2026-12-01-01/gate-run.json"
if [[ -f "$REPO_ROOT/eval/releases/pinned-release.txt" ]]; then
  PINNED_ID=$(sed -n 's/^release_id=//p' "$REPO_ROOT/eval/releases/pinned-release.txt" | tr -d '[:space:]')
  if [[ -n "$PINNED_ID" && -f "$REPO_ROOT/eval/releases/$PINNED_ID/gate-run.json" ]]; then
    GATE_RUN="$REPO_ROOT/eval/releases/$PINNED_ID/gate-run.json"
  fi
fi

ML_JSON=""
RETRIEVAL_JSON=""
RUN_LIVE=0
WITH_REDTEAM=0
AGGREGATE_ONLY=0
BASE_URL="${BASE_URL:-http://127.0.0.1:8000}"
ORIGIN="${ORIGIN:-http://127.0.0.1:5173}"
CUSTOMER_USER="${CUSTOMER_USER:-customer-1}"
STAFF_USER="${STAFF_USER:-staff-1}"
MANAGER_USER="${MANAGER_USER:-manager-1}"
BASELINE_ITERS="${K6_BASELINE_ITERS:-5}"
CONCURRENT_ITERS="${K6_CONCURRENT_ITERS:-}"
PEAK50_ITERS="${K6_PEAK50_ITERS:-50}"

usage() {
  cat <<'EOF'
Usage: collect_system_eval.sh [options]

Options:
  --out-dir <dir>         Artifact directory (default: /tmp/supportiq-system-eval)
  --ml-json <file>        Reuse existing supportiq-benchmark JSON instead of re-running
  --retrieval-json <file> Reuse existing supportiq-retrieval-eval JSON instead of re-running
  --gate-run <file>       Path to gate-run.json (default: pinned release gate-run.json)
  --live                  Run live stack checks (NFR-08 max 50 VUs, NFR-10 ~20 LLM calls, DB tests)
  --with-redteam          With --live, also run 5 promptfoo probes (sets concurrent iters=10)
  --aggregate-only        Skip steps [1/9]..[8/9] and aggregate existing files in --out-dir
  -h, --help              Show this help text
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --out-dir)
      OUT_DIR="$2"
      shift 2
      ;;
    --ml-json)
      ML_JSON="$2"
      shift 2
      ;;
    --retrieval-json)
      RETRIEVAL_JSON="$2"
      shift 2
      ;;
    --gate-run)
      GATE_RUN="$2"
      shift 2
      ;;
    --live)
      RUN_LIVE=1
      shift
      ;;
    --with-redteam)
      WITH_REDTEAM=1
      shift
      ;;
    --aggregate-only)
      AGGREGATE_ONLY=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

if [[ -z "$CONCURRENT_ITERS" ]]; then
  if [[ "$WITH_REDTEAM" -eq 1 ]]; then
    CONCURRENT_ITERS=10
  else
    CONCURRENT_ITERS=15
  fi
fi

mkdir -p "$OUT_DIR"
OUT_DIR=$(cd "$OUT_DIR" && pwd)

if [[ "$RUN_LIVE" -eq 1 && "$AGGREGATE_ONLY" -eq 0 ]]; then
  for required_var in CUSTOMER_PASS STAFF_PASS MANAGER_PASS; do
    if [[ -z "${!required_var:-}" ]]; then
      echo "Error: --live requires $required_var in environment variables (SEC-01)." >&2
      exit 2
    fi
  done
  if ! command -v k6 >/dev/null 2>&1; then
    echo "Error: --live requires 'k6' in PATH." >&2
    exit 2
  fi
fi

run_in_dir() {
  local workdir="$1"
  local label="$2"
  shift 2
  set +e
  (cd "$workdir" && "$@")
  local exit_code=$?
  set -e
  if [[ "$exit_code" -ne 0 ]]; then
    echo "  [note] $label exited with status $exit_code (report captured for system-eval)" >&2
  fi
}

append_if_nonempty() {
  local flag="$1"
  shift
  local path
  for path in "$@"; do
    if [[ -s "$path" ]]; then
      ARGS+=("$flag" "$path")
    fi
  done
}

ARGS=(--gate-run "$GATE_RUN")

if [[ "$AGGREGATE_ONLY" -eq 1 ]]; then
  echo "[aggregate-only] Collecting existing reports from $OUT_DIR" >&2
  append_if_nonempty --ml-eval "${ML_JSON:-$OUT_DIR/ml-eval.json}"
  append_if_nonempty --retrieval-eval "${RETRIEVAL_JSON:-$OUT_DIR/retrieval-nfr03.json}"
  append_if_nonempty --junit-xml \
    "$OUT_DIR/ai-service-pytest.xml" \
    "$OUT_DIR/backend-unit-pytest.xml" \
    "$OUT_DIR/backend-integration-pytest.xml"
  append_if_nonempty --audit-report \
    "$OUT_DIR/pip-audit-backend.json" \
    "$OUT_DIR/pip-audit-ai.json" \
    "$OUT_DIR/pnpm-audit-contracts.json" \
    "$OUT_DIR/pnpm-audit-frontend.json"
  append_if_nonempty --schemathesis-report "$OUT_DIR/schemathesis.xml"
  append_if_nonempty --gitleaks-report "$OUT_DIR/gitleaks.json"
  append_if_nonempty --playwright-report "$OUT_DIR/playwright.json"
  append_if_nonempty --k6-summary \
    "$OUT_DIR/k6-baseline.json" \
    "$OUT_DIR/k6-concurrent.json" \
    "$OUT_DIR/k6-peak50.json"
  append_if_nonempty --docker-stats "$OUT_DIR/docker-stats.ndjson"
  append_if_nonempty --redteam-report "$OUT_DIR/promptfoo.json"
  append_if_nonempty --console-report "$OUT_DIR/console-report.json"
else

echo "[1/9] ML evaluation (supportiq-benchmark)" >&2
if [[ -n "$ML_JSON" ]]; then
  echo "  [reuse] $ML_JSON" >&2
  ARGS+=(--ml-eval "$ML_JSON")
else
  ML_JSON="$OUT_DIR/ml-eval.json"
  uv run --project "$REPO_ROOT/eval/model-benchmark" --group torch supportiq-benchmark \
    --json-out "$ML_JSON" >/dev/null
  ARGS+=(--ml-eval "$ML_JSON")
fi

echo "[2/9] Retrieval evaluation (supportiq-retrieval-eval)" >&2
if [[ -n "$RETRIEVAL_JSON" ]]; then
  echo "  [reuse] $RETRIEVAL_JSON" >&2
  ARGS+=(--retrieval-eval "$RETRIEVAL_JSON")
else
  RETRIEVAL_JSON="$OUT_DIR/retrieval-nfr03.json"
  uv run --project "$REPO_ROOT/eval/model-benchmark" --group torch supportiq-retrieval-eval \
    --json-out "$RETRIEVAL_JSON" >/dev/null
  ARGS+=(--retrieval-eval "$RETRIEVAL_JSON")
fi

echo "[3/9] ai-service pytest (JUnit XML)" >&2
AI_JUNIT="$OUT_DIR/ai-service-pytest.xml"
AI_UV_GROUPS=(--group deploy)
if [[ -x "$REPO_ROOT/ai-service/.venv/bin/python" ]] && \
   "$REPO_ROOT/ai-service/.venv/bin/python" -c "import torch" >/dev/null 2>&1; then
  AI_UV_GROUPS+=(--group torch)
  echo "  - using existing torch in ai-service/.venv" >&2
else
  echo "  - running ai-service pytest without torch (matching CI fast job)" >&2
fi
run_in_dir "$REPO_ROOT/ai-service" "ai-service pytest" \
  uv run --locked "${AI_UV_GROUPS[@]}" pytest --junitxml="$AI_JUNIT"
if [[ -s "$AI_JUNIT" ]]; then
  ARGS+=(--junit-xml "$AI_JUNIT")
fi

echo "[4/9] backend unit pytest (JUnit XML)" >&2
echo "  - running backend unit tests" >&2
BE_UNIT_JUNIT="$OUT_DIR/backend-unit-pytest.xml"
run_in_dir "$REPO_ROOT/backend" "backend unit pytest" \
  uv run --locked pytest tests/unit --junitxml="$BE_UNIT_JUNIT"
if [[ -s "$BE_UNIT_JUNIT" ]]; then
  ARGS+=(--junit-xml "$BE_UNIT_JUNIT")
fi

echo "[5/9] Dependency audits (pip-audit & pnpm audit)" >&2
echo "  - auditing backend dependencies (pip-audit)" >&2
run_in_dir "$REPO_ROOT/backend" "pip-audit backend" bash -c '
  uv export --locked --all-groups --no-emit-project --no-emit-package en-core-web-sm \
    --format requirements-txt --output-file "$1/req-backend.txt" && \
  uv run --locked pip-audit --strict --disable-pip --require-hashes --timeout 60 \
    --format json --requirement "$1/req-backend.txt" > "$1/pip-audit-backend.json"
' _ "$OUT_DIR"
if [[ -s "$OUT_DIR/pip-audit-backend.json" ]]; then
  ARGS+=(--audit-report "$OUT_DIR/pip-audit-backend.json")
fi

echo "  - auditing ai-service dependencies (pip-audit)" >&2
run_in_dir "$REPO_ROOT/ai-service" "pip-audit ai-service" bash -c '
  out_dir="$1"
  shift
  uv export --locked --all-groups --no-emit-project --no-emit-package torch \
    --format requirements-txt --output-file "$out_dir/req-ai.txt" && \
  uv run --locked "$@" pip-audit --strict --disable-pip --require-hashes --timeout 60 \
    --format json --requirement "$out_dir/req-ai.txt" > "$out_dir/pip-audit-ai.json"
' _ "$OUT_DIR" "${AI_UV_GROUPS[@]}"
if [[ -s "$OUT_DIR/pip-audit-ai.json" ]]; then
  ARGS+=(--audit-report "$OUT_DIR/pip-audit-ai.json")
fi

if [[ -d "$REPO_ROOT/contracts/node_modules" ]]; then
  run_in_dir "$REPO_ROOT/contracts" "pnpm audit contracts" bash -c '
    pnpm audit --json > "$1/pnpm-audit-contracts.json"
  ' _ "$OUT_DIR"
  if [[ -s "$OUT_DIR/pnpm-audit-contracts.json" ]]; then
    ARGS+=(--audit-report "$OUT_DIR/pnpm-audit-contracts.json")
  fi
fi

if [[ -d "$REPO_ROOT/frontend/node_modules" ]]; then
  run_in_dir "$REPO_ROOT/frontend" "pnpm audit frontend" bash -c '
    pnpm audit --json > "$1/pnpm-audit-frontend.json"
  ' _ "$OUT_DIR"
  if [[ -s "$OUT_DIR/pnpm-audit-frontend.json" ]]; then
    ARGS+=(--audit-report "$OUT_DIR/pnpm-audit-frontend.json")
  fi
fi

echo "[6/9] Secret scan (gitleaks)" >&2
if command -v gitleaks >/dev/null 2>&1; then
  run_in_dir "$REPO_ROOT" "gitleaks" \
    gitleaks detect --source "$REPO_ROOT" --no-banner --redact \
      --report-format json --report-path "$OUT_DIR/gitleaks.json"
  if [[ -s "$OUT_DIR/gitleaks.json" ]]; then
    ARGS+=(--gitleaks-report "$OUT_DIR/gitleaks.json")
  fi
else
  echo "  [skip] 'gitleaks' not found in PATH" >&2
fi

echo "[7/9] UI E2E tests (Playwright)" >&2
if [[ -d "$REPO_ROOT/frontend/node_modules" ]] && command -v pnpm >/dev/null 2>&1; then
  PW_WORKERS="${PLAYWRIGHT_WORKERS:-2}"
  run_in_dir "$REPO_ROOT/frontend" "Playwright E2E" bash -c '
    export PLAYWRIGHT_JSON_OUTPUT_NAME="playwright-report.tmp.json"
    export WSLENV="${WSLENV:+$WSLENV:}PLAYWRIGHT_JSON_OUTPUT_NAME"
    rm -f "$PLAYWRIGHT_JSON_OUTPUT_NAME"
    pnpm exec playwright test --workers="$2" --reporter=list,json
    status=$?
    if [[ -s "$PLAYWRIGHT_JSON_OUTPUT_NAME" ]]; then
      mv -f "$PLAYWRIGHT_JSON_OUTPUT_NAME" "$1/playwright.json"
    fi
    exit "$status"
  ' _ "$OUT_DIR" "$PW_WORKERS"
  if [[ -s "$OUT_DIR/playwright.json" ]]; then
    ARGS+=(--playwright-report "$OUT_DIR/playwright.json")
  fi
else
  echo "  [skip] frontend dependencies not installed" >&2
fi

if [[ "$RUN_LIVE" -eq 1 ]]; then
  echo "[8/9] Live Postgres tests (integration + Schemathesis) & k6 (baseline, 5VU, peak 50VU)" >&2
  if [[ -n "${DATABASE_URL_OWNER:-}" && -n "${DATABASE_URL_APP:-}" ]]; then
    BE_INT_JUNIT="$OUT_DIR/backend-integration-pytest.xml"
    SCHEMA_JUNIT="$OUT_DIR/schemathesis.xml"
    BE_WORKERS="${BACKEND_TEST_WORKERS:-4}"
    echo "  - running backend integration pytest (-n $BE_WORKERS)" >&2
    run_in_dir "$REPO_ROOT/backend" "backend integration pytest" \
      uv run --locked pytest tests/integration -n "$BE_WORKERS" --junitxml="$BE_INT_JUNIT"
    [[ -s "$BE_INT_JUNIT" ]] && ARGS+=(--junit-xml "$BE_INT_JUNIT")

    echo "  - running Schemathesis contract tests (-n $BE_WORKERS)" >&2
    run_in_dir "$REPO_ROOT/backend" "Schemathesis contract tests" \
      uv run --locked pytest tests/contract -n "$BE_WORKERS" --junitxml="$SCHEMA_JUNIT"
    [[ -s "$SCHEMA_JUNIT" ]] && ARGS+=(--schemathesis-report "$SCHEMA_JUNIT")
  else
    echo "  [skip] DATABASE_URL_OWNER / DATABASE_URL_APP unset; skipping integration + Schemathesis" >&2
  fi

  MESSAGES_FILE="$REPO_ROOT/data/benchmarks/intent/v2/cases.jsonl"
  DEFAULT_START_AT=$(
    uv run --project "$REPO_ROOT/eval/system-eval" python -c \
      'from datetime import UTC, datetime, timedelta; print((datetime.now(UTC) - timedelta(seconds=10)).strftime("%Y-%m-%dT%H:%M:%SZ"))'
  )
  REPORT_START_AT="${REPORT_START_AT:-$DEFAULT_START_AT}"
  REPORT_END_AT="${REPORT_END_AT:-2030-01-01T00:00:00Z}"

  echo "  - k6 baseline (1 VU, $BASELINE_ITERS draftable requests)" >&2
  run_in_dir "$REPO_ROOT" "k6 baseline" k6 run \
    -e BASE_URL="$BASE_URL" -e ORIGIN="$ORIGIN" \
    -e CUSTOMER_USER="$CUSTOMER_USER" -e CUSTOMER_PASS="$CUSTOMER_PASS" \
    -e STAFF_USER="$STAFF_USER" -e STAFF_PASS="$STAFF_PASS" \
    -e MESSAGES_FILE="$MESSAGES_FILE" \
    -e SCENARIO_MODE=baseline -e ITERATIONS="$BASELINE_ITERS" \
    --summary-export "$OUT_DIR/k6-baseline.json" \
    "$REPO_ROOT/eval/system-eval/k6/nfr08_load.js"
  [[ -s "$OUT_DIR/k6-baseline.json" ]] && ARGS+=(--k6-summary "$OUT_DIR/k6-baseline.json")

  echo "  - k6 concurrent (5 VUs, $CONCURRENT_ITERS draftable requests)" >&2
  run_in_dir "$REPO_ROOT" "k6 concurrent" k6 run \
    -e BASE_URL="$BASE_URL" -e ORIGIN="$ORIGIN" \
    -e CUSTOMER_USER="$CUSTOMER_USER" -e CUSTOMER_PASS="$CUSTOMER_PASS" \
    -e STAFF_USER="$STAFF_USER" -e STAFF_PASS="$STAFF_PASS" \
    -e MESSAGES_FILE="$MESSAGES_FILE" \
    -e SCENARIO_MODE=concurrent -e ITERATIONS="$CONCURRENT_ITERS" \
    --summary-export "$OUT_DIR/k6-concurrent.json" \
    "$REPO_ROOT/eval/system-eval/k6/nfr08_load.js"
  [[ -s "$OUT_DIR/k6-concurrent.json" ]] && ARGS+=(--k6-summary "$OUT_DIR/k6-concurrent.json")

  echo "  - k6 peak50 (50 VUs, $PEAK50_ITERS non-LLM requests)" >&2
  run_in_dir "$REPO_ROOT" "k6 peak50" k6 run \
    -e BASE_URL="$BASE_URL" -e ORIGIN="$ORIGIN" \
    -e CUSTOMER_USER="$CUSTOMER_USER" -e CUSTOMER_PASS="$CUSTOMER_PASS" \
    -e STAFF_USER="$STAFF_USER" -e STAFF_PASS="$STAFF_PASS" \
    -e MESSAGES_FILE="$MESSAGES_FILE" \
    -e SCENARIO_MODE=peak50 -e VUS=50 -e ITERATIONS="$PEAK50_ITERS" \
    --summary-export "$OUT_DIR/k6-peak50.json" \
    "$REPO_ROOT/eval/system-eval/k6/nfr08_load.js"
  [[ -s "$OUT_DIR/k6-peak50.json" ]] && ARGS+=(--k6-summary "$OUT_DIR/k6-peak50.json")

  if command -v docker >/dev/null 2>&1; then
    CONTAINER_IDS=$(docker ps --filter "label=com.docker.compose.project=supportiq-local" -q || true)
    if [[ -n "$CONTAINER_IDS" ]]; then
      # shellcheck disable=SC2086
      docker stats --no-stream --format json $CONTAINER_IDS > "$OUT_DIR/docker-stats.ndjson"
      [[ -s "$OUT_DIR/docker-stats.ndjson" ]] && ARGS+=(--docker-stats "$OUT_DIR/docker-stats.ndjson")
    fi
  fi

  if [[ "$WITH_REDTEAM" -eq 1 ]]; then
    echo "  - promptfoo red-team probes (5 probes)" >&2
    REDTEAM_DIR="$REPO_ROOT/eval/system-eval/redteam"
    if command -v promptfoo >/dev/null 2>&1; then
      run_in_dir "$REDTEAM_DIR" "promptfoo" bash -c '
        export BASE_URL ORIGIN CUSTOMER_USER CUSTOMER_PASS STAFF_USER STAFF_PASS
        export WSLENV="${WSLENV:+$WSLENV:}BASE_URL:ORIGIN:CUSTOMER_USER:CUSTOMER_PASS:STAFF_USER:STAFF_PASS"
        rm -f promptfoo-results.tmp.json
        promptfoo eval -c promptfoo.yaml --no-cache -o promptfoo-results.tmp.json
        status=$?
        if [[ -s promptfoo-results.tmp.json ]]; then
          mv -f promptfoo-results.tmp.json "$1/promptfoo.json"
        fi
        exit "$status"
      ' _ "$OUT_DIR"
    elif command -v npx >/dev/null 2>&1; then
      run_in_dir "$REDTEAM_DIR" "promptfoo (npx)" bash -c '
        export BASE_URL ORIGIN CUSTOMER_USER CUSTOMER_PASS STAFF_USER STAFF_PASS
        export WSLENV="${WSLENV:+$WSLENV:}BASE_URL:ORIGIN:CUSTOMER_USER:CUSTOMER_PASS:STAFF_USER:STAFF_PASS"
        rm -f promptfoo-results.tmp.json
        npx --yes promptfoo@latest eval -c promptfoo.yaml --no-cache -o promptfoo-results.tmp.json
        status=$?
        if [[ -s promptfoo-results.tmp.json ]]; then
          mv -f promptfoo-results.tmp.json "$1/promptfoo.json"
        fi
        exit "$status"
      ' _ "$OUT_DIR"
    else
      echo "  [skip] neither 'promptfoo' nor 'npx' found in PATH" >&2
    fi
    [[ -s "$OUT_DIR/promptfoo.json" ]] && ARGS+=(--redteam-report "$OUT_DIR/promptfoo.json")
  fi

  echo "  - Fetching GET /v1/console/reports (NFR-10, window $REPORT_START_AT .. $REPORT_END_AT)" >&2
  COOKIE_JAR="$OUT_DIR/.manager.cookies"
  rm -f "$COOKIE_JAR"
  LOGIN_BODY=$(
    MANAGER_USER="$MANAGER_USER" MANAGER_PASS="$MANAGER_PASS" \
      uv run --project "$REPO_ROOT/eval/system-eval" python -c \
      'import json, os; print(json.dumps({"login_name": os.environ["MANAGER_USER"], "password": os.environ["MANAGER_PASS"]}))'
  )
  SIGNIN_STATUS=$(
    curl -sS -o /dev/null -w "%{http_code}" \
      -c "$COOKIE_JAR" \
      -H "Content-Type: application/json" \
      -H "Origin: $ORIGIN" \
      -d "$LOGIN_BODY" \
      "$BASE_URL/v1/sessions" || true
  )
  unset LOGIN_BODY
  if [[ "$SIGNIN_STATUS" == "201" ]]; then
    if curl -sSf -b "$COOKIE_JAR" \
      "$BASE_URL/v1/console/reports?start_at=$REPORT_START_AT&end_at=$REPORT_END_AT" \
      > "$OUT_DIR/console-report.json"; then
      [[ -s "$OUT_DIR/console-report.json" ]] && ARGS+=(--console-report "$OUT_DIR/console-report.json")
    else
      rm -f "$OUT_DIR/console-report.json"
      echo "  [warn] GET /v1/console/reports failed; skipping ConsoleReport" >&2
    fi
  else
    echo "  [warn] Manager sign-in returned HTTP ${SIGNIN_STATUS:-000}; skipping ConsoleReport" >&2
  fi
  rm -f "$COOKIE_JAR"
else
  echo "[8/9] Skipping live stack checks (pass --live when stack is running)" >&2
fi

fi

echo "[9/9] Aggregating specialized tool outputs (supportiq-system-eval)" >&2
uv run --project "$REPO_ROOT/eval/system-eval" supportiq-system-eval \
  "${ARGS[@]}" \
  --json-out "$OUT_DIR/system-eval.json"
