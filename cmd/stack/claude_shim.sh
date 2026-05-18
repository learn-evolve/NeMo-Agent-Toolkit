#!/usr/bin/env bash
# claude_shim.sh — `harness claude-shim <sub>` for the local Claude-CLI ↔ OpenAI HTTP shim.
#
# The shim is implemented in pure Python (std lib only) at bin/claude-shim.
# It exposes OpenAI-compatible /v1/chat/completions and /v1/models so any
# tool that speaks the OpenAI API (openevolve, LiteLLM clients, etc.) can
# drive Anthropic Claude through the locally-installed `claude` CLI — no
# API key required, the CLI's existing auth is used.
#
# Usage: harness claude-shim {up|down|status|logs|url|ping}

set -euo pipefail
# shellcheck source=../../shlib/common.sh
. "$(dirname "$0")/../../shlib/common.sh"

HOST="${CLAUDE_SHIM_HOST:-127.0.0.1}"
PORT="${CLAUDE_SHIM_PORT:-11435}"
MODEL="${CLAUDE_SHIM_MODEL:-claude-sonnet-4-6}"
BUDGET="${CLAUDE_SHIM_BUDGET_USD:-5.0}"

BIN="$HARNESS_BIN/claude-shim"
LOGS_DIR="$HARNESS_STATE/logs/stack"
AGENTS_STATE="$HARNESS_STATE/agents"
PIDFILE="$AGENTS_STATE/claude-shim.pid"
LOGFILE="$LOGS_DIR/claude-shim.log"

mkdir -p "$LOGS_DIR" "$AGENTS_STATE"

_running() {
  [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null
}

_url() { echo "http://${HOST}:${PORT}"; }

cmd_up() {
  if _running; then
    ok "claude-shim: already running (pid=$(cat "$PIDFILE"))"
    return 0
  fi
  if ! have claude; then
    err "claude CLI not on PATH — the shim has nothing to dispatch to"
    return 1
  fi
  [ -x "$BIN" ] || die "shim binary missing or not executable: $BIN"
  info "claude-shim: starting on $(_url) (model=$MODEL, budget=\$$BUDGET, log=$LOGFILE)"
  nohup python3 "$BIN" \
        --host "$HOST" --port "$PORT" \
        --default-model "$MODEL" \
        --budget-usd "$BUDGET" \
        >>"$LOGFILE" 2>&1 < /dev/null & echo $! > "$PIDFILE"
  sleep 1
  if _running; then
    ok "claude-shim: up (pid=$(cat "$PIDFILE")) on $(_url)"
  else
    err "claude-shim: failed to start; see $LOGFILE"
    rm -f "$PIDFILE"
    tail -n 30 "$LOGFILE" >&2 || true
    return 1
  fi
}

cmd_down() {
  if ! _running; then
    info "claude-shim: not running"
    rm -f "$PIDFILE"
    return 0
  fi
  local pid; pid=$(cat "$PIDFILE")
  info "claude-shim: stopping (pid=$pid)"
  kill "$pid" 2>/dev/null || true
  sleep 1
  kill -0 "$pid" 2>/dev/null && kill -9 "$pid" 2>/dev/null || true
  rm -f "$PIDFILE"
  ok "claude-shim: down"
}

cmd_status() {
  if _running; then
    ok "claude-shim: up (pid=$(cat "$PIDFILE")) on $(_url) model=$MODEL"
  else
    info "claude-shim: down"
  fi
}

cmd_ping() {
  if ! _running; then
    err "claude-shim: not running — try: harness claude-shim up"
    return 1
  fi
  curl -fsS --max-time 5 "$(_url)/health" || { err "/health failed"; return 1; }
  echo
}

cmd_logs() {
  local tail_n="${1:-50}"
  [ -f "$LOGFILE" ] || { warn "no log yet at $LOGFILE"; return 0; }
  tail -n "$tail_n" "$LOGFILE"
}

cmd_url() { _url; }

usage() {
  cat >&2 <<EOF
harness claude-shim <subcommand>

  up                  start OpenAI-compatible shim on $(_url)
  down                stop the shim
  status              up/down + URL
  ping                hit /health
  logs [N]            tail last N log lines (default 50)
  url                 print the http:// URL clients should use as api_base

env vars (override at invocation):
  CLAUDE_SHIM_HOST       (default 127.0.0.1)
  CLAUDE_SHIM_PORT       (default 11435)
  CLAUDE_SHIM_MODEL      (default claude-sonnet-4-6)
  CLAUDE_SHIM_BUDGET_USD (default 5.0; 0 disables)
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
