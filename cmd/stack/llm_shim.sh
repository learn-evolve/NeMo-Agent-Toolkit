#!/usr/bin/env bash
# llm_shim.sh — `harness llm-shim <sub>` for the local LLM HTTP shim.
set -euo pipefail
# shellcheck source=../../shlib/common.sh
. "$(dirname "$0")/../../shlib/common.sh"

HOST="${LLM_SHIM_HOST:-127.0.0.1}"
PORT="${LLM_SHIM_PORT:-11435}"
MODEL="${LLM_SHIM_MODEL:-${HARNESS_REASONING_MODEL:-gpt-5.4-mini}}"
BUDGET="${LLM_SHIM_BUDGET_USD:-5.0}"
BACKEND="${LLM_SHIM_BACKEND:-codex}"

BIN="$HARNESS_BIN/llm-shim"
LOGS_DIR="$HARNESS_STATE/logs/stack"
AGENTS_STATE="$HARNESS_STATE/agents"
PIDFILE="$AGENTS_STATE/llm-shim.pid"
LOGFILE="$LOGS_DIR/llm-shim.log"

mkdir -p "$LOGS_DIR" "$AGENTS_STATE"

_running_pid() {
  if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
    cat "$PIDFILE"
    return 0
  fi
  return 1
}

_running() { _running_pid >/dev/null; }
_url() { echo "http://${HOST}:${PORT}"; }

cmd_up() {
  local pid
  if pid=$(_running_pid); then
    printf '%s\n' "$pid" > "$PIDFILE"
    ok "llm-shim: already running (pid=$pid) on $(_url)"
    return 0
  fi
  if [ "$BACKEND" = codex ] && ! have codex; then
    err "local Codex CLI not on PATH — the shim has nothing to dispatch to"
    return 1
  fi
  [ -x "$BIN" ] || die "shim binary missing or not executable: $BIN"
  info "llm-shim: starting on $(_url) (backend=$BACKEND, model=$MODEL, budget=\$$BUDGET, log=$LOGFILE)"
  setsid bash -c '
    set -u
    while true; do
      printf "[llm-shim-supervisor] starting child at %s\n" "$(date -u +%FT%TZ)"
      "$0" --host "$1" --port "$2" --default-model "$3" --budget-usd "$4" --backend "$5"
      rc=$?
      printf "[llm-shim-supervisor] child exited rc=%s at %s; restarting in 1s\n" "$rc" "$(date -u +%FT%TZ)"
      sleep 1
    done
  ' "$BIN" "$HOST" "$PORT" "$MODEL" "$BUDGET" "$BACKEND" >>"$LOGFILE" 2>&1 < /dev/null & echo $! > "$PIDFILE"
  sleep 1
  if _running; then
    ok "llm-shim: up (pid=$(cat "$PIDFILE")) on $(_url)"
  else
    err "llm-shim: failed to start; see $LOGFILE"
    rm -f "$PIDFILE"
    tail -n 30 "$LOGFILE" >&2 || true
    return 1
  fi
}

cmd_down() {
  local pid
  if ! pid=$(_running_pid); then
    info "llm-shim: not running"
    rm -f "$PIDFILE"
    return 0
  fi
  info "llm-shim: stopping (pid=$pid)"
  kill -- "-$pid" 2>/dev/null || kill "$pid" 2>/dev/null || true
  sleep 1
  kill -0 "$pid" 2>/dev/null && kill -9 -- "-$pid" 2>/dev/null || true
  kill -0 "$pid" 2>/dev/null && kill -9 "$pid" 2>/dev/null || true
  rm -f "$PIDFILE"
  ok "llm-shim: down"
}

cmd_status() {
  local pid
  if pid=$(_running_pid); then
    ok "llm-shim: up (pid=$pid) on $(_url) backend=$BACKEND model=$MODEL"
  else
    info "llm-shim: down"
  fi
}

cmd_ping() {
  if ! _running; then
    err "llm-shim: not running — try: harness llm-shim up"
    return 1
  fi
  curl -fsS --max-time 5 "$(_url)/health" || { err "/health failed"; return 1; }
  echo
}

cmd_logs() {
  local tail_n="${1:-50}"
  if [ -f "$LOGFILE" ]; then
    tail -n "$tail_n" "$LOGFILE"
  else
    warn "no log yet at $LOGFILE"
  fi
}

cmd_url() { _url; }

usage() {
  cat >&2 <<EOF
harness llm-shim <subcommand>

  up                  start OpenAI-compatible shim on $(_url)
  down                stop the shim
  status              up/down + URL
  ping                hit /health
  logs [N]            tail last N log lines (default 50)
  url                 print the http:// URL clients should use as api_base

env vars (override at invocation):
  LLM_SHIM_HOST       (default 127.0.0.1)
  LLM_SHIM_PORT       (default 11435)
  LLM_SHIM_BACKEND    codex | openai | openai-compatible | anthropic | anthropic-compatible
  LLM_SHIM_BASE_URL   upstream URL for non-codex backends
  LLM_SHIM_API_KEY    upstream API key for non-codex backends
  LLM_SHIM_MODEL      (default gpt-5.4-mini)
  LLM_SHIM_BUDGET_USD (default 5.0; 0 disables)
EOF
}

sub="${1:-}"; shift || true
case "$sub" in
  up)     cmd_up "$@" ;;
  down)   cmd_down "$@" ;;
  status) cmd_status "$@" ;;
  ping)   cmd_ping "$@" ;;
  logs)   cmd_logs "$@" ;;
  url)    cmd_url "$@" ;;
  -h|--help|help|"") usage ;;
  *) usage; exit 2 ;;
esac
