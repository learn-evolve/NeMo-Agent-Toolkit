#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
for name in codex-shim claude-shim claude-shim-narrator cloud-shim llm-shim-high llm-shim-mid llm-shim-low; do
  pidfile="$ROOT/state/agents/${name}.pid"
  if [[ -s "$pidfile" ]]; then
    pid="$(cat "$pidfile")"
    if kill -0 "$pid" 2>/dev/null; then
      kill "$pid" 2>/dev/null || true
      echo "$name stopped pid=$pid"
    fi
    rm -f "$pidfile"
  fi
done
