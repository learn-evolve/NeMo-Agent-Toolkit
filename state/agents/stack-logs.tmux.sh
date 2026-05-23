#!/usr/bin/env bash
set -euo pipefail
LOGS_DIR="/home/jetson1/.learning-harness/state/logs/stack"
cd "/home/jetson1/.learning-harness"
printf '[stack-logs] streaming %s/*.log (Ctrl-b d detaches tmux)\n' "$LOGS_DIR"
while true; do
  mapfile -t files < <(find "$LOGS_DIR" -maxdepth 1 -type f -name '*.log' | sort)
  if [ "${#files[@]}" -eq 0 ]; then
    sleep 1
    continue
  fi
  timeout 10 tail -n 0 -F "${files[@]}" || true
done
