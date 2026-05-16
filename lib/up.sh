#!/usr/bin/env bash
# up.sh — `harness up|down|status|restart|logs|agents` production launcher.
# Brings the local stack up in dependency order per planning/100-build-plan §22
# (Stage C C.7 — first real evolution loop runtime needs):
#
#   Redis container -> Ollama container -> obs_bridge ROS node -> innate-os agents
#
# Hard rules:
#   - Pure bash; no new python deps.
#   - Idempotent (up-when-up is a no-op).
#   - `harness up` exits 0 even if optional components fail (e.g. ros2 not sourced).
#     Required components: redis, ollama. Optional: obs_bridge, agents.
set -euo pipefail
# shellcheck source=common.sh
. "$(dirname "$0")/common.sh"

LIB_DIR="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")"
HARNESS_BIN="${HARNESS_BIN:-$HARNESS_ROOT/bin}"
INNATE_OS_DIR="${INNATE_OS_DIR:-$HOME/innate-os}"
EVOLUTION_DIR="${EVOLUTION_DIR:-$HARNESS_ROOT/evolution}"
CONTROL_DIR="${CONTROL_DIR:-$HARNESS_ROOT/control}"

STACK_STATE="$HARNESS_STATE/stack.json"
AGENTS_STATE="$HARNESS_STATE/agents"
LOGS_DIR="$HARNESS_ROOT/logging/stack"

# Innate-os agents the launcher can supervise. Order = startup order.
INNATE_AGENTS=(harness_agent role_agent)
# Optional agents (not auto-started by `harness up`, but addressable via `harness agents`).
OPTIONAL_AGENTS=(watcher_agent voice_agent feedback_daemon frame_cal)
ALL_AGENTS=("${INNATE_AGENTS[@]}" "${OPTIONAL_AGENTS[@]}")

ensure_dir "$AGENTS_STATE" >/dev/null 2>&1 || mkdir -p "$AGENTS_STATE"
ensure_dir "$LOGS_DIR" >/dev/null 2>&1 || mkdir -p "$LOGS_DIR"

# ---- state I/O ------------------------------------------------------------

now_iso() { date -u +%Y-%m-%dT%H:%M:%SZ; }

# Read a JSON-ish field from stack.json without jq (best-effort, no jq dep).
# Stack format is a tiny flat object: { "redis": {"state":"up","since":"..."}, ... }
_stack_get() {
  local comp="$1" field="$2"
  [ -f "$STACK_STATE" ] || { echo ""; return 0; }
  python3 - "$STACK_STATE" "$comp" "$field" <<'PY' 2>/dev/null || echo ""
import json, sys
path, comp, field = sys.argv[1], sys.argv[2], sys.argv[3]
try:
    with open(path) as f: d = json.load(f)
    print(d.get(comp, {}).get(field, ""))
except Exception:
    print("")
PY
}

_stack_set() {
  local comp="$1" state="$2" extra="${3:-}"
  ensure_dir "$(dirname "$STACK_STATE")" >/dev/null 2>&1 || mkdir -p "$(dirname "$STACK_STATE")"
  [ -f "$STACK_STATE" ] || echo '{}' > "$STACK_STATE"
  python3 - "$STACK_STATE" "$comp" "$state" "$extra" "$(now_iso)" <<'PY' 2>/dev/null || true
import json, sys
path, comp, state, extra, ts = sys.argv[1:6]
try:
    with open(path) as f: d = json.load(f)
except Exception:
    d = {}
entry = d.get(comp, {})
entry["state"] = state
entry["since"] = ts
if extra: entry["info"] = extra
d[comp] = entry
with open(path, "w") as f: json.dump(d, f, indent=2)
PY
}

# ---- component primitives -------------------------------------------------

_dispatch_redis()  { bash "$LIB_DIR/redis.sh"  "$@"; }
_dispatch_ollama() { bash "$LIB_DIR/ollama.sh" "$@"; }

_redis_up() {
  info "redis: starting"
  if _dispatch_redis up; then
    _stack_set redis up "container=harness-redis"
    ok "redis: up"
    return 0
  else
    _stack_set redis failed
    err "redis: failed to start"
    return 1
  fi
}

_redis_down() {
  info "redis: stopping"
  _dispatch_redis down || warn "redis down returned non-zero"
  _stack_set redis down
}

_ollama_up() {
  info "ollama: starting"
  if _dispatch_ollama up; then
    _stack_set ollama up "container=ollama"
    ok "ollama: up"
    return 0
  else
    _stack_set ollama failed
    err "ollama: failed to start"
    return 1
  fi
}

_ollama_down() {
  info "ollama: stopping"
  _dispatch_ollama down || warn "ollama down returned non-zero"
  _stack_set ollama down
}

# obs_bridge: optional. Requires ros2 sourced on PATH.
_obs_bridge_up() {
  info "obs_bridge: starting"
  if ! have ros2; then
    warn "obs_bridge: ros2 not on PATH — skipping (source your ROS 2 setup.bash first)"
    _stack_set obs_bridge skipped "ros2 not sourced"
    return 0
  fi
  local pidfile="$AGENTS_STATE/obs_bridge.pid"
  local logfile="$LOGS_DIR/obs_bridge.log"
  if [ -f "$pidfile" ] && kill -0 "$(cat "$pidfile")" 2>/dev/null; then
    ok "obs_bridge: already running (pid=$(cat "$pidfile"))"
    return 0
  fi
  ( cd "$INNATE_OS_DIR" && \
    nohup ros2 launch obs_bridge obs_bridge.launch.py \
      >>"$logfile" 2>&1 < /dev/null & echo $! > "$pidfile" ) \
    && _stack_set obs_bridge up "pid=$(cat "$pidfile" 2>/dev/null)" \
    && ok "obs_bridge: up (pid=$(cat "$pidfile" 2>/dev/null))"
}

_obs_bridge_down() {
  info "obs_bridge: stopping"
  local pidfile="$AGENTS_STATE/obs_bridge.pid"
  if [ -f "$pidfile" ]; then
    local pid; pid=$(cat "$pidfile")
    if kill -0 "$pid" 2>/dev/null; then
      kill "$pid" 2>/dev/null || true
      sleep 1
      kill -0 "$pid" 2>/dev/null && kill -9 "$pid" 2>/dev/null || true
    fi
    rm -f "$pidfile"
  fi
  _stack_set obs_bridge down
}

# ---- innate-os agents -----------------------------------------------------

_agent_pidfile() { echo "$AGENTS_STATE/$1.pid"; }
_agent_logfile() { echo "$LOGS_DIR/$1.log"; }

_agent_is_running() {
  local name="$1"
  local pf; pf=$(_agent_pidfile "$name")
  [ -f "$pf" ] || return 1
  kill -0 "$(cat "$pf")" 2>/dev/null
}

_agent_start() {
  local name="$1"
  if _agent_is_running "$name"; then
    ok "agent $name: already running (pid=$(cat "$(_agent_pidfile "$name")"))"
    return 0
  fi
  if [ ! -f "$INNATE_OS_DIR/agents/${name}.py" ]; then
    warn "agent $name: no entrypoint at $INNATE_OS_DIR/agents/${name}.py — skipping"
    return 1
  fi
  local pf; pf=$(_agent_pidfile "$name")
  local lf; lf=$(_agent_logfile "$name")
  info "agent $name: starting"
  ( cd "$INNATE_OS_DIR" && \
    PYTHONPATH="$CONTROL_DIR:$EVOLUTION_DIR:${PYTHONPATH:-}" \
      nohup python3 -m "agents.$name" \
      >>"$lf" 2>&1 < /dev/null & echo $! > "$pf" )
  sleep 0.3
  if _agent_is_running "$name"; then
    _stack_set "agent.$name" up "pid=$(cat "$pf")"
    ok "agent $name: up (pid=$(cat "$pf"))"
    return 0
  else
    _stack_set "agent.$name" failed
    err "agent $name: failed to start — see $lf"
    rm -f "$pf"
    return 1
  fi
}

_agent_stop() {
  local name="$1"
  local pf; pf=$(_agent_pidfile "$name")
  if [ ! -f "$pf" ]; then
    warn "agent $name: not running (no pidfile)"
    _stack_set "agent.$name" down
    return 0
  fi
  local pid; pid=$(cat "$pf")
  info "agent $name: stopping (pid=$pid)"
  if kill -0 "$pid" 2>/dev/null; then
    kill "$pid" 2>/dev/null || true
    sleep 1
    kill -0 "$pid" 2>/dev/null && kill -9 "$pid" 2>/dev/null || true
  fi
  rm -f "$pf"
  _stack_set "agent.$name" down
  ok "agent $name: stopped"
}

_agents_up() {
  local rc=0
  for a in "${INNATE_AGENTS[@]}"; do
    _agent_start "$a" || rc=1
  done
  return $rc
}

_agents_down() {
  for a in "${ALL_AGENTS[@]}"; do
    if _agent_is_running "$a"; then
      _agent_stop "$a"
    fi
  done
}

# ---- subcommand: up -------------------------------------------------------

cmd_up_usage() {
  cat >&2 <<'EOF'
harness up [--no-ros] [--no-agents] [<component>]

  Bring up the local stack in dependency order:
    redis (required) -> ollama (required) -> obs_bridge (ROS, optional) -> agents (optional)

  Options:
    --no-ros        skip obs_bridge (do not invoke `ros2 launch`)
    --no-agents     skip innate-os agents (harness_agent, role_agent)
    <component>     bring up only one: redis | ollama | obs_bridge | agents | <agent_name>

  Exits 0 even if optional components fail (warning logged). Required components
  (redis, ollama) are checked; their failure is reported but does not abort up
  for the remaining components.
EOF
}

cmd_up() {
  local no_ros=0 no_agents=0 only=""
  while [ $# -gt 0 ]; do
    case "$1" in
      --no-ros)    no_ros=1; shift ;;
      --no-agents) no_agents=1; shift ;;
      -h|--help)   cmd_up_usage; return 0 ;;
      --) shift; break ;;
      -*) err "unknown flag: $1"; cmd_up_usage; return 2 ;;
      *)  only="$1"; shift ;;
    esac
  done

  if [ -n "$only" ]; then
    case "$only" in
      redis)      _redis_up      || true; return 0 ;;
      ollama)     _ollama_up     || true; return 0 ;;
      obs_bridge) _obs_bridge_up || true; return 0 ;;
      agents)     _agents_up     || true; return 0 ;;
      *)
        # Maybe it's an individual agent name.
        if [ -f "$INNATE_OS_DIR/agents/${only}.py" ]; then
          _agent_start "$only" || true
          return 0
        fi
        err "unknown component: $only"; return 2
        ;;
    esac
  fi

  info "harness up: bringing stack up in dependency order"
  _redis_up  || warn "redis up failed — continuing"
  _ollama_up || warn "ollama up failed — continuing"
  if [ "$no_ros" = 0 ]; then
    _obs_bridge_up || warn "obs_bridge up failed — continuing"
  else
    info "obs_bridge: skipped (--no-ros)"
    _stack_set obs_bridge skipped "--no-ros"
  fi
  if [ "$no_agents" = 0 ]; then
    _agents_up || warn "one or more agents failed — continuing"
  else
    info "agents: skipped (--no-agents)"
    for a in "${INNATE_AGENTS[@]}"; do
      _stack_set "agent.$a" skipped "--no-agents"
    done
  fi
  ok "harness up: complete (see: harness status)"
  return 0
}

# ---- subcommand: down -----------------------------------------------------

cmd_down_usage() {
  cat >&2 <<'EOF'
harness down [<component>]

  Stop the stack in reverse dependency order (agents -> obs_bridge -> ollama -> redis).
  Or pass one component name to stop only that.
EOF
}

cmd_down() {
  local only="${1:-}"
  if [ -n "$only" ]; then
    case "$only" in
      -h|--help) cmd_down_usage; return 0 ;;
      redis)      _redis_down;      return 0 ;;
      ollama)     _ollama_down;     return 0 ;;
      obs_bridge) _obs_bridge_down; return 0 ;;
      agents)     _agents_down;     return 0 ;;
      *)
        if [ -f "$INNATE_OS_DIR/agents/${only}.py" ]; then
          _agent_stop "$only"
          return 0
        fi
        err "unknown component: $only"; return 2
        ;;
    esac
  fi
  info "harness down: reversing stack"
  _agents_down
  _obs_bridge_down
  _ollama_down
  _redis_down
  ok "harness down: complete"
}

# ---- subcommand: status ---------------------------------------------------

_component_state() {
  # echo "<state>\t<pid_or_container>"
  local comp="$1"
  case "$comp" in
    redis)
      if have docker && docker ps --format '{{.Names}}' 2>/dev/null | grep -q '^harness-redis$'; then
        echo -e "up\tharness-redis"
      else
        echo -e "not running\t-"
      fi
      ;;
    ollama)
      if have docker && docker ps --format '{{.Names}}' 2>/dev/null | grep -q '^ollama$'; then
        echo -e "up\tollama"
      else
        echo -e "not running\t-"
      fi
      ;;
    obs_bridge)
      local pf="$AGENTS_STATE/obs_bridge.pid"
      if [ -f "$pf" ] && kill -0 "$(cat "$pf")" 2>/dev/null; then
        echo -e "up\t$(cat "$pf")"
      else
        echo -e "not running\t-"
      fi
      ;;
    agent.*)
      local name="${comp#agent.}"
      if _agent_is_running "$name"; then
        echo -e "up\t$(cat "$(_agent_pidfile "$name")")"
      else
        echo -e "not running\t-"
      fi
      ;;
    *)
      echo -e "unknown\t-"
      ;;
  esac
}

cmd_status() {
  printf '%-22s %-12s %-18s %s\n' COMPONENT STATE PID/CONTAINER SINCE
  printf '%-22s %-12s %-18s %s\n' "----------" "-----" "-------------" "-----"
  local rows=(redis ollama obs_bridge)
  for a in "${INNATE_AGENTS[@]}"; do rows+=("agent.$a"); done
  local row state_pid state pid since
  for row in "${rows[@]}"; do
    state_pid=$(_component_state "$row")
    state=${state_pid%%$'\t'*}
    pid=${state_pid##*$'\t'}
    since=$(_stack_get "$row" since)
    [ -z "$since" ] && since="-"
    printf '%-22s %-12s %-18s %s\n' "$row" "$state" "$pid" "$since"
  done
}

# ---- subcommand: restart --------------------------------------------------

cmd_restart() {
  local comp="${1:-}"
  [ -n "$comp" ] || die "usage: harness restart <component>"
  cmd_down "$comp" || true
  sleep 0.5
  cmd_up "$comp" || true
}

# ---- subcommand: logs -----------------------------------------------------

cmd_logs() {
  local comp="${1:-}"; shift || true
  [ -n "$comp" ] || die "usage: harness logs <component> [--tail N]"
  local tail_n=100
  while [ $# -gt 0 ]; do
    case "$1" in
      --tail) tail_n="$2"; shift 2 ;;
      *) die "unknown arg: $1" ;;
    esac
  done
  case "$comp" in
    redis)      have docker && docker logs --tail "$tail_n" harness-redis ;;
    ollama)     have docker && docker logs --tail "$tail_n" ollama ;;
    obs_bridge) tail -n "$tail_n" "$LOGS_DIR/obs_bridge.log" 2>/dev/null || warn "no log yet" ;;
    *)
      if [ -f "$LOGS_DIR/${comp}.log" ]; then
        tail -n "$tail_n" "$LOGS_DIR/${comp}.log"
      else
        die "no log for component: $comp (looked in $LOGS_DIR/${comp}.log)"
      fi
      ;;
  esac
}

# ---- subcommand: agents ---------------------------------------------------

cmd_agents_usage() {
  cat >&2 <<'EOF'
harness agents <subcommand>

  list                    enumerate innate-os agents (entrypoints under innate-os/agents/)
  start <name>            start one agent (python -m agents.<name>)
  stop <name>             stop one agent (by pidfile)
  status [<name>]         per-agent state (or all)

  Known agents:
    core:     harness_agent, role_agent
    optional: watcher_agent, voice_agent, feedback_daemon, frame_cal
EOF
}

cmd_agents() {
  local sub="${1:-}"; shift || true
  case "$sub" in
    list)
      printf '%-22s %s\n' NAME ENTRYPOINT
      for a in "${ALL_AGENTS[@]}"; do
        local ep="$INNATE_OS_DIR/agents/${a}.py"
        if [ -f "$ep" ]; then
          printf '%-22s %s\n' "$a" "$ep"
        else
          printf '%-22s %s\n' "$a" "(missing: $ep)"
        fi
      done
      ;;
    start)
      local n="${1:-}"; [ -n "$n" ] || die "usage: harness agents start <name>"
      _agent_start "$n"
      ;;
    stop)
      local n="${1:-}"; [ -n "$n" ] || die "usage: harness agents stop <name>"
      _agent_stop "$n"
      ;;
    status)
      local target="${1:-}"
      if [ -n "$target" ]; then
        if _agent_is_running "$target"; then
          ok "$target: running (pid=$(cat "$(_agent_pidfile "$target")"))"
        else
          warn "$target: not running"
        fi
      else
        printf '%-22s %-12s %s\n' AGENT STATE PID
        for a in "${ALL_AGENTS[@]}"; do
          if _agent_is_running "$a"; then
            printf '%-22s %-12s %s\n' "$a" "running" "$(cat "$(_agent_pidfile "$a")")"
          else
            printf '%-22s %-12s %s\n' "$a" "stopped" "-"
          fi
        done
      fi
      ;;
    -h|--help|help|"") cmd_agents_usage ;;
    *) cmd_agents_usage; return 2 ;;
  esac
}

# ---- dispatcher -----------------------------------------------------------

usage() {
  cat >&2 <<'EOF'
harness up | down | status | restart | logs | agents

Production launcher for the local stack (Stage C C.7 runtime).

  up      [--no-ros] [--no-agents] [<component>]  bring stack up
  down    [<component>]                           stop one or all
  status                                          per-component table
  restart <component>                             stop+start one
  logs    <component> [--tail N]                  view logs
  agents  <list|start|stop|status>                wrap individual agents

Components: redis, ollama, obs_bridge, agents (or any innate-os agent name).
EOF
}

main() {
  local cmd="${1:-}"; shift || true
  case "$cmd" in
    up)      cmd_up      "$@" ;;
    down)    cmd_down    "$@" ;;
    status)  cmd_status  "$@" ;;
    restart) cmd_restart "$@" ;;
    logs)    cmd_logs    "$@" ;;
    agents)  cmd_agents  "$@" ;;
    -h|--help|help|"") usage ;;
    *) err "unknown subcommand: $cmd"; usage; return 2 ;;
  esac
}

main "$@"
