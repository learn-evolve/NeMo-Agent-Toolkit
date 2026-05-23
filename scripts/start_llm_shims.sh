#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
mkdir -p "$ROOT/state/agents" "$ROOT/state/logs/continuous"

start_shim() {
  local name="$1"
  local script="$2"
  local port="$3"
  shift 3
  local pidfile="$ROOT/state/agents/${name}.pid"
  local logfile="$ROOT/state/logs/continuous/${name}.log"
  if [[ -s "$pidfile" ]] && kill -0 "$(cat "$pidfile")" 2>/dev/null; then
    echo "$name already running pid=$(cat "$pidfile") port=$port"
    return
  fi
  setsid python "$ROOT/scripts/$script" --host 127.0.0.1 --port "$port" "$@" >"$logfile" 2>&1 < /dev/null &
  echo $! > "$pidfile"
  echo "$name started pid=$! port=$port"
}

start_shim llm-shim-high codex_llm_shim.py "${HARNESS_LLM_SHIM_HIGH_PORT:-11435}" \
  --models "${HARNESS_CODEX_SHIM_MODELS:-gpt-5.5-fast,gpt-5.5,codex-default,gpt-5,gpt-5.1}" \
  ${HARNESS_CODEX_MODEL:+--codex-model "$HARNESS_CODEX_MODEL"}
start_shim llm-shim-mid codex_llm_shim.py "${HARNESS_LLM_SHIM_MID_PORT:-11436}" \
  --models "${HARNESS_CODEX_SHIM_MODELS:-gpt-5.5-fast,gpt-5.5,codex-default,gpt-5,gpt-5.1}" \
  ${HARNESS_CODEX_MODEL:+--codex-model "$HARNESS_CODEX_MODEL"}
start_shim llm-shim-low codex_llm_shim.py "${HARNESS_LLM_SHIM_LOW_PORT:-11437}" \
  --models "${HARNESS_CODEX_SHIM_MODELS:-gpt-5.5-fast,gpt-5.5,codex-default,gpt-5,gpt-5.1}" \
  ${HARNESS_CODEX_MODEL:+--codex-model "$HARNESS_CODEX_MODEL"}
start_shim claude-shim-narrator claude_llm_shim.py "${HARNESS_CLAUDE_NARRATOR_SHIM_PORT:-11438}" \
  --models "${HARNESS_CLAUDE_SHIM_MODELS:-claude-sonnet-4-6,sonnet,opus}"
start_shim cloud-shim cloud_llm_shim.py "${HARNESS_CLOUD_SHIM_PORT:-11439}" \
  --models "${HARNESS_CLOUD_SHIM_MODELS:-gpt-4o-mini,gpt-4o,gpt-5}"
