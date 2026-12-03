#!/usr/bin/env bash
# The checks of the smoke test of the local run (docs/design/local-run.md, Testing and
# evaluation). Each check runs once, without a retry.
#
#   running  after `local-run.sh start`: one readiness check of backend on its port, one through
#            the proxy of frontend, one load of the entry module of the app, and one sign-in of
#            customer-1 through that proxy at each allowed origin, localhost and 127.0.0.1,
#            which proves the seed and both origins
#   kept     after a later start: the checks of running, and the setup of that start found the
#            demo data already there (seed.skipped), so the data was kept
#   ai       after a start with AI: one readiness check of ai-service on its port, which does
#            not depend on the LLM (ERR-19); then that no text was sent to the LLM: the
#            suggestion job table of backend holds no row, and the log of ai-service of this
#            start holds no event of a draft step
#   stopped  after `local-run.sh stop`: no container of the project remains, and every port is
#            free
#   observability
#            after a start with --observability: Grafana answers each of the six dashboards by
#            its fixed UID, each in the folder SupportIQ, and its home dashboard is System
#            overview (docs/design/telemetry-export-and-dashboards.md, Errors and guardrails)
#
# Each password is read from .local-run/secrets.env, or for Grafana from
# LOCAL_GRAFANA_ADMIN_PASSWORD when the environment sets it, and reaches curl on standard input,
# never on a command line or in the output.
#
# Usage: deploy/local/tests/smoke-check.sh running | kept | ai | stopped | observability
set -euo pipefail

ROOT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)
readonly ROOT_DIR
readonly SHARED_ENV_FILE="$ROOT_DIR/deploy/local/local-run.env"
readonly SECRETS_FILE="$ROOT_DIR/.local-run/secrets.env"
readonly PROJECT=supportiq-local
readonly REQUEST_TIMEOUT_S=10
readonly SESSION_CREATED=201
# The five events of a draft step: each draft step records exactly one of them (ai-service
# README, Events).
readonly DRAFT_STEP_EVENTS='draft\.generated|draft\.abstained|escalation\.recommended|llm\.call_failed|grounding\.check_failed'
# The fixed UIDs of the files of deploy/observability/dashboards/, their folder, their tag, and
# the title of the home dashboard (docs/design/telemetry-export-and-dashboards.md, Dashboards).
readonly DASHBOARD_UIDS="supportiq-system-overview supportiq-ai-pipeline supportiq-staff-outcomes \
supportiq-ticket-trace supportiq-backend supportiq-ai-service"
readonly DASHBOARD_FOLDER=SupportIQ
readonly DASHBOARD_TAG=supportiq
readonly HOME_DASHBOARD_TITLE="System overview"

fail() {
  echo "smoke-check.sh: $1" >&2
  exit 1
}

setting() {
  sed -n "s/^$1=//p" "$2" | tail -n 1
}

frontend_port=$(setting LOCAL_FRONTEND_PORT "$SHARED_ENV_FILE")
backend_port=$(setting LOCAL_BACKEND_PORT "$SHARED_ENV_FILE")
ai_service_port=$(setting LOCAL_AI_SERVICE_PORT "$SHARED_ENV_FILE")
grafana_port=$(setting LOCAL_GRAFANA_PORT "$SHARED_ENV_FILE")
readonly frontend_port backend_port ai_service_port grafana_port

check_ready() {
  curl --fail --silent --show-error --max-time "$REQUEST_TIMEOUT_S" --output /dev/null \
    "http://127.0.0.1:$backend_port/health/ready" || fail "backend is not ready on its port"
  echo "backend is ready on 127.0.0.1:$backend_port"
  curl --fail --silent --show-error --max-time "$REQUEST_TIMEOUT_S" --output /dev/null \
    "http://127.0.0.1:$frontend_port/health/ready" || fail "backend is not ready through frontend"
  echo "backend is ready through the proxy of frontend on 127.0.0.1:$frontend_port"
  curl --fail --silent --show-error --max-time "$REQUEST_TIMEOUT_S" --output /dev/null \
    "http://127.0.0.1:$frontend_port/src/app/main.tsx" || fail "the dev server cannot transform the app"
  echo "the dev server transforms the entry module of the app"
}

# Sign in as customer-1 at one origin of the page, through the proxy of frontend.
sign_in_at() {
  local origin=$1 status
  status=$(printf '{"login_name":"customer-1","password":"%s"}' \
    "$(setting SEED_PASSWORD_CUSTOMER "$SECRETS_FILE")" \
    | curl --silent --show-error --max-time "$REQUEST_TIMEOUT_S" --output /dev/null \
      --write-out '%{http_code}' --header 'Content-Type: application/json' \
      --header "Origin: $origin" --data-binary @- "$origin/v1/sessions") \
    || fail "the sign-in request at $origin failed"
  [ "$status" = "$SESSION_CREATED" ] || fail "the sign-in of customer-1 at $origin answered $status"
  echo "customer-1 signed in at $origin"
}

check_running() {
  check_ready
  sign_in_at "http://localhost:$frontend_port"
  sign_in_at "http://127.0.0.1:$frontend_port"
}

check_kept() {
  check_running
  # `stop` removes the containers, so the log of backend-setup holds only this start.
  docker compose --project-name "$PROJECT" logs --no-log-prefix backend-setup \
    | grep -q '"event":"seed.skipped"' \
    || fail "the setup of this start did not find the demo data of the first start"
  echo "the demo data of the first start was kept"
}

# No step sends a customer message and the seed creates no ticket, so no draft step may run: with
# the dummy key of the CI job, a draft step would send text out of the runner.
check_ai() {
  local container jobs log
  curl --fail --silent --show-error --max-time "$REQUEST_TIMEOUT_S" --output /dev/null \
    "http://127.0.0.1:$ai_service_port/health/ready" || fail "ai-service is not ready on its port"
  echo "ai-service is ready on 127.0.0.1:$ai_service_port"
  container=$(docker ps --quiet --filter "label=com.docker.compose.project=$PROJECT" \
    --filter label=com.docker.compose.service=postgres) \
    || fail "the containers of the project $PROJECT cannot be listed"
  [ -n "$container" ] || fail "no container of postgres runs"
  # Over the socket of the container, where the image trusts local connections, so no password
  # is needed.
  jobs=$(docker exec "$container" psql --no-psqlrc --username postgres --dbname supportiq \
    --tuples-only --no-align --command 'SELECT count(*) FROM suggestion_jobs') \
    || fail "the rows of suggestion_jobs cannot be counted"
  [ "$jobs" = 0 ] || fail "the suggestion job table of backend counts $jobs, not 0"
  echo "the suggestion job table of backend holds no row"
  # Read into a variable first, so that pipefail cannot hide a match when grep stops early.
  # `stop` removes the containers, so the log holds only this start.
  log=$(docker compose --project-name "$PROJECT" logs --no-log-prefix ai-service) \
    || fail "the log of ai-service cannot be read"
  grep -q '"event":"release\.loaded"' <<< "$log" \
    || fail "the log of ai-service holds no release.loaded, so it is not the log of this start"
  if grep -qE "\"event\":\"($DRAFT_STEP_EVENTS)\"" <<< "$log"; then
    fail "the log of ai-service holds an event of a draft step"
  fi
  echo "the log of ai-service holds no event of a draft step, so no text was sent to the LLM"
}

# One GET of the API of Grafana as its account admin, with the password of the environment or of
# secrets.env, as local-run.sh passes it. The password goes in a curl config on standard input,
# where a backslash and a double quote are escaped.
grafana_get() {
  local password=${LOCAL_GRAFANA_ADMIN_PASSWORD:-}
  if [ -z "$password" ]; then password=$(setting LOCAL_GRAFANA_ADMIN_PASSWORD "$SECRETS_FILE"); fi
  password=${password//\\/\\\\}
  password=${password//\"/\\\"}
  printf 'user = "admin:%s"\n' "$password" \
    | curl --config - --fail --silent --show-error --max-time "$REQUEST_TIMEOUT_S" \
      "http://127.0.0.1:$grafana_port$1"
}

check_observability() {
  local uid answer
  for uid in $DASHBOARD_UIDS; do
    answer=$(grafana_get "/api/dashboards/uid/$uid") || fail "Grafana has no dashboard $uid"
    grep -qF "\"folderTitle\":\"$DASHBOARD_FOLDER\"" <<< "$answer" \
      || fail "the dashboard $uid is not in the folder $DASHBOARD_FOLDER"
  done
  echo "Grafana has the six dashboards, each in the folder $DASHBOARD_FOLDER"
  # Grafana 13 loads the file of default_home_dashboard_path as a dashboard of its own, with
  # another UID, and answers the home request with a redirect to it.
  answer=$(grafana_get /api/dashboards/home) || fail "Grafana does not answer its home dashboard"
  home_uid=$(sed -n 's|.*"redirectUri" *: *"/d/\([^/"]*\).*|\1|p' <<< "$answer")
  [ -n "$home_uid" ] || fail "the home dashboard of Grafana is not a redirect to a dashboard"
  answer=$(grafana_get "/api/dashboards/uid/$home_uid") || fail "Grafana has no dashboard $home_uid"
  # Only System overview has this title, on no panel and no link of any of the six files.
  grep -qE "\"title\" *: *\"$HOME_DASHBOARD_TITLE\"" <<< "$answer" \
    || fail "the home dashboard of Grafana is not $HOME_DASHBOARD_TITLE"
  grep -qE "\"tags\" *: *\[ *\"$DASHBOARD_TAG\" *\]" <<< "$answer" \
    || fail "the home dashboard of Grafana lacks the tag $DASHBOARD_TAG"
  echo "the home dashboard of Grafana is $HOME_DASHBOARD_TITLE"
}

check_stopped() {
  local name port
  [ -z "$(docker compose --project-name "$PROJECT" ps --all --quiet)" ] \
    || fail "a container of the project $PROJECT remains"
  for name in LOCAL_FRONTEND_PORT LOCAL_BACKEND_PORT LOCAL_AI_SERVICE_PORT LOCAL_GRAFANA_PORT \
    LOCAL_DB_PORT; do
    port=$(setting "$name" "$SHARED_ENV_FILE")
    if [ "$name" = LOCAL_DB_PORT ]; then port=${LOCAL_DB_PORT:-$port}; fi
    if (: < "/dev/tcp/127.0.0.1/$port") 2> /dev/null; then fail "port $port is still taken"; fi
  done
  echo "no container of the local run remains, and its ports are free"
}

case "${1:-}" in
  running) check_running ;;
  kept) check_kept ;;
  ai) check_ai ;;
  stopped) check_stopped ;;
  observability) check_observability ;;
  *) fail "usage: deploy/local/tests/smoke-check.sh running | kept | ai | stopped | observability" ;;
esac
