#!/usr/bin/env bash
# foxglove.sh — `harness foxglove <sub>` for the ros-humble-foxglove-bridge.
#
# Starts the foxglove WebSocket bridge so the operator can open
# https://app.foxglove.dev in any browser and connect to the robot's
# live ROS2 topics on ws://<robot-ip>:8765.
#
# Usage: harness foxglove {up|down|status|logs|url}

set -euo pipefail
# shellcheck source=../../shlib/common.sh
. "$(dirname "$0")/../../shlib/common.sh"

PORT="${HARNESS_FOXGLOVE_PORT:-8765}"
LOGS_DIR="$HARNESS_ROOT/state/logs/stack"
AGENTS_STATE="$HARNESS_STATE/agents"
PIDFILE="$AGENTS_STATE/foxglove.pid"
LOGFILE="$LOGS_DIR/foxglove.log"

ensure_dir "$LOGS_DIR" >/dev/null 2>&1 || mkdir -p "$LOGS_DIR"
ensure_dir "$AGENTS_STATE" >/dev/null 2>&1 || mkdir -p "$AGENTS_STATE"

_running() {
  [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null
}

_existing_pid() {
  pgrep -f '/foxglove_bridge/foxglove_bridge\b' | head -1 || true
}

_robot_ip() {
  # First non-loopback IPv4 we can find. Falls back to localhost.
  hostname -I 2>/dev/null | awk '{print $1}' | head -1 || echo "127.0.0.1"
}

cmd_up() {
  if _running; then
    ok "foxglove: already running (pid=$(cat "$PIDFILE"))"
    return 0
  fi
  local existing; existing="$(_existing_pid)"
  if [ -n "$existing" ] && kill -0 "$existing" 2>/dev/null; then
    echo "$existing" > "$PIDFILE"
    local ip; ip=$(_robot_ip)
    ok "foxglove: adopted existing process (pid=$existing)"
    info "  url: ws://${ip}:${PORT}"
    return 0
  fi
  if ! have ros2; then
    err "ros2 not on PATH — source /opt/ros/humble/setup.bash first"
    return 1
  fi
  if ! ros2 pkg prefix foxglove_bridge >/dev/null 2>&1; then
    err "foxglove_bridge package not found; install with:"
    err "  sudo apt install ros-humble-foxglove-bridge"
    return 1
  fi
  info "foxglove: starting on port $PORT (log: $LOGFILE)"
  ( setsid ros2 launch foxglove_bridge foxglove_bridge_launch.xml \
        port:="$PORT" \
        >>"$LOGFILE" 2>&1 < /dev/null & echo $! > "$PIDFILE" )
  sleep 1
  if _running; then
    local ip; ip=$(_robot_ip)
    ok "foxglove: up (pid=$(cat "$PIDFILE"))"
    info "  open https://app.foxglove.dev → Open connection → Foxglove WebSocket"
    info "  url: ws://${ip}:${PORT}"
  else
    err "foxglove: failed to start; see $LOGFILE"
    rm -f "$PIDFILE"
    return 1
  fi
}

cmd_down() {
  if ! _running; then
    local existing; existing="$(_existing_pid)"
    if [ -n "$existing" ] && kill -0 "$existing" 2>/dev/null; then
      info "foxglove: stopping orphan process (pid=$existing)"
      kill "$existing" 2>/dev/null || true
      sleep 1
      kill -0 "$existing" 2>/dev/null && kill -9 "$existing" 2>/dev/null || true
      ok "foxglove: down"
    else
      info "foxglove: not running"
    fi
    rm -f "$PIDFILE"
    return 0
  fi
  local pid; pid=$(cat "$PIDFILE")
  info "foxglove: stopping (pid=$pid)"
  kill "$pid" 2>/dev/null || true
  sleep 1
  kill -0 "$pid" 2>/dev/null && kill -9 "$pid" 2>/dev/null || true
  rm -f "$PIDFILE"
  ok "foxglove: down"
}

cmd_status() {
  if _running; then
    local ip; ip=$(_robot_ip)
    ok "foxglove: up (pid=$(cat "$PIDFILE")) on ws://${ip}:${PORT}"
  else
    info "foxglove: down"
  fi
}

cmd_logs() {
  local tail_n="${1:-50}"
  [ -f "$LOGFILE" ] || { warn "no log yet at $LOGFILE"; return 0; }
  tail -n "$tail_n" "$LOGFILE"
}

cmd_url() {
  local ip; ip=$(_robot_ip)
  echo "ws://${ip}:${PORT}"
}

usage() {
  cat >&2 <<EOF
harness foxglove <subcommand>

  up                  start foxglove_bridge on :$PORT (requires ros2 sourced)
  down                stop the bridge
  status              up/down + connection URL
  logs [N]            tail last N log lines (default 50)
  url                 print the ws:// URL to paste into app.foxglove.dev
EOF
}

sub="${1:-}"; shift || true
case "$sub" in
  up)     cmd_up "$@" ;;
  down)   cmd_down "$@" ;;
  status) cmd_status "$@" ;;
  logs)   cmd_logs "$@" ;;
  url)    cmd_url "$@" ;;
  -h|--help|help|"") usage ;;
  *) usage; exit 2 ;;
esac
