#!/usr/bin/env bash
# Renders the before and after PNGs of the visual refresh design next to this script.
# Needs the frontend and contracts dependencies installed and the Playwright Chromium browser.
# Starts the Prism mock on port 4010 and the Vite dev server on port 5199 unless they already
# run, and stops what it started.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../../../.." && pwd)"
pids=()

stop() {
  for pid in "${pids[@]}"; do
    kill -- "-$pid" 2>/dev/null || kill "$pid" 2>/dev/null || true
  done
}
trap stop EXIT

listening() {
  curl -s -o /dev/null -m 3 "$1"
}

if ! listening http://127.0.0.1:4010/health; then
  setsid pnpm --dir "$root/contracts" run mock >/dev/null 2>&1 &
  pids+=($!)
fi
if ! listening http://localhost:5199/; then
  setsid pnpm --dir "$root/frontend" exec vite --port 5199 --strictPort >/dev/null 2>&1 &
  pids+=($!)
fi

for _ in $(seq 1 60); do
  if listening http://127.0.0.1:4010/health && listening http://localhost:5199/; then
    break
  fi
  sleep 1
done

node "$here/capture.cjs"
