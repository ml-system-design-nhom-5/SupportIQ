#!/usr/bin/env bash
# Renders the before and after PNGs of the visual refresh design next to this script.
# Needs the frontend and contracts dependencies installed and the Playwright Chromium browser.
# Starts the Prism mock on port 4010 and the Vite dev server on port 5199 unless they already
# run, and stops what it started. Runs on the bash 3.2 of macOS and on Linux.
set -euo pipefail
# Job control gives each background server its own process group, so `stop` ends the server
# with the processes it started; macOS has no `setsid`.
set -m
here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../../../.." && pwd)"
pids=()

stop() {
  # bash 3.2 treats an empty array as unset under `set -u`.
  for pid in ${pids[@]+"${pids[@]}"}; do
    kill -- "-$pid" 2>/dev/null || kill "$pid" 2>/dev/null || true
  done
}
trap stop EXIT

listening() {
  curl -s -o /dev/null -m 3 "$1"
}

if ! listening http://127.0.0.1:4010/health; then
  pnpm --dir "$root/contracts" run mock >/dev/null 2>&1 &
  pids+=($!)
fi
if ! listening http://localhost:5199/; then
  pnpm --dir "$root/frontend" exec vite --port 5199 --strictPort >/dev/null 2>&1 &
  pids+=($!)
fi

for _ in $(seq 1 60); do
  if listening http://127.0.0.1:4010/health && listening http://localhost:5199/; then
    break
  fi
  sleep 1
done

node "$here/capture.cjs"
