#!/usr/bin/env bash
# codex_agent.sh — maintain the tmux session used by harness stack windows.
set -euo pipefail
# shellcheck source=../../shlib/common.sh
. "$(dirname "$0")/../../shlib/common.sh"

SESSION="${HARNESS_CODEX_TMUX_SESSION:-harness-codex-agent}"
LOGS_DIR="$HARNESS_STATE/logs/stack"
AGENTS_STATE="$HARNESS_STATE/agents"
PIDFILE="$AGENTS_STATE/codex-agent.pid"
LOGFILE="$LOGS_DIR/codex-agent.log"

mkdir -p "$LOGS_DIR" "$AGENTS_STATE"

_running() {
  have tmux || return 1
  tmux has-session -t "$SESSION" 2>/dev/null
}

_pane_pid() {
  tmux display-message -p -t "$SESSION:0" '#{pane_pid}' 2>/dev/null || true
}

cmd_up() {
  have tmux || { err "tmux not on PATH"; return 1; }
  if _running; then
    local pid; pid=$(_pane_pid)
    [ -n "$pid" ] && printf '%s\n' "$pid" > "$PIDFILE"
    ok "codex-agent: tmux session already running ($SESSION pid=${pid:-tmux})"
    return 0
  fi
  info "codex-agent: starting tmux session $SESSION"
  tmux new-session -d -s "$SESSION" -c "$HARNESS_ROOT" "${SHELL:-/bin/bash}" -l
  tmux rename-window -t "$SESSION:0" shell 2>/dev/null || true
  local pid; pid=$(_pane_pid)
  [ -n "$pid" ] && printf '%s\n' "$pid" > "$PIDFILE"
  {
    printf 'codex-agent tmux session %s started at %s\n' "$SESSION" "$(date -u +%FT%TZ)"
    printf 'attach with: tmux attach -t %s\n' "$SESSION"
  } >>"$LOGFILE"
  ok "codex-agent: up ($SESSION pid=${pid:-tmux})"
}

cmd_down() {
  if _running; then
    info "codex-agent: stopping tmux session $SESSION"
    tmux kill-session -t "$SESSION" 2>/dev/null || true
  else
    info "codex-agent: not running"
  fi
  rm -f "$PIDFILE"
  ok "codex-agent: down"
}

cmd_status() {
  if _running; then
    local pid; pid=$(_pane_pid)
    ok "codex-agent: up ($SESSION pid=${pid:-tmux})"
  else
    info "codex-agent: down"
  fi
}

cmd_logs() {
  local tail_n="${1:-50}"
  [ -f "$LOGFILE" ] || { warn "no log yet at $LOGFILE"; return 0; }
  tail -n "$tail_n" "$LOGFILE"
}

usage() {
  cat >&2 <<EOF
harness codex-agent <subcommand>

  up                  start tmux session $SESSION
  down                stop it
  status              report state
  logs [N]            tail last N log lines
EOF
}

sub="${1:-}"; shift || true
case "$sub" in
  up)     cmd_up "$@" ;;
  down)   cmd_down "$@" ;;
  status) cmd_status "$@" ;;
  logs)   cmd_logs "$@" ;;
  -h|--help|help|"") usage ;;
  *) usage; exit 2 ;;
esac
