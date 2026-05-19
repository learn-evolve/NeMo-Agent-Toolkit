#!/usr/bin/env bash
# up.sh — `harness up|down|status|restart|logs|agents` production launcher.
# Brings the local stack up in dependency order:
#
#   Redis container -> foxglove -> continuous services -> innate-os agents
#
# Hard rules:
#   - Pure bash; no new python deps.
#   - Idempotent (up-when-up is a no-op).
#   - `harness up` exits 0 even if optional components fail (e.g. ros2 not sourced).
#     Required components: redis. Optional: foxglove, continuous services, agents.
set -euo pipefail
# shellcheck source=../../shlib/common.sh
. "$(dirname "$0")/../../shlib/common.sh"

LIB_DIR="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")"
HARNESS_BIN="${HARNESS_BIN:-$HARNESS_ROOT/bin}"
INNATE_OS_DIR="${INNATE_OS_DIR:-$HOME/innate-os}"

STACK_STATE="$HARNESS_STATE/stack.json"
AGENTS_STATE="$HARNESS_STATE/agents"
LOGS_DIR="$HARNESS_ROOT/state/logs/stack"

# Innate-os agents the launcher can supervise. Order = startup order.
INNATE_AGENTS=(harness_agent role_agent)
# Optional agents (not auto-started by `harness up`, but addressable via `harness agents`).
OPTIONAL_AGENTS=(watcher_agent voice_agent feedback_daemon frame_cal)
ALL_AGENTS=("${INNATE_AGENTS[@]}" "${OPTIONAL_AGENTS[@]}")

# Continuous-planner services. These are the LONG-RUNNING perception/control
# nodes the BT planner *signals* (via ctl.task.set, ctl.goal.override) rather
# than calling as blocking skills. Bringing them up in this order ensures
# goal_router (the bus↔/arm_goal+/task/prompt bridge) is alive before the
# others publish overrides.
#
# Each entry: "<name>:<launch-cmd>". Spaces in the cmd are OK.
CONTINUOUS_SERVICES=(
  # ── sysmon — runs FIRST so it can resurrect anything else that dies ──
  "sysmon:env HARNESS_ROOT=$HARNESS_ROOT HARNESS_STATE=$HARNESS_STATE python3 $HOME/skills/sysmon/skill.py"
  # low-ingest owns Redis fan-out. It is a supervised service, not a BT leaf,
  # so tree termination cannot accidentally kill the bus router.
  "low-ingest:env HARNESS_ROOT=$HARNESS_ROOT HARNESS_STATE=$HARNESS_STATE python3 $HOME/skills/low-ingest/skill.py start"
  # ── innate suite — robot drivers + perception + arm planner + cloud ─
  # One launch covers everything ROS-side the harness needs:
  #   robot_state_publisher, bringup_core, lidar, main_camera, stereo_depth,
  #   arm_core, seg_localize_track, task_filter_node, sampling_controller,
  #   obs_bridge, and (with_cloud:=true, default) the cloud bridges:
  #   perception_bridge, innate_logger, innate_uninavid, innate_training_node,
  #   brain_client. See maurice_bringup.launch.py for the launch-arg knobs.
  # Override at boot by passing launch args, e.g.
  #   ros2 launch maurice_bringup maurice_bringup.launch.py \
  #     task_prompt:='find a red cup' with_yolo:=true with_cloud:=false
  "maurice_bringup:ros2 launch maurice_bringup maurice_bringup.launch.py"
  # ── harness continuous-planner tier ──────────────────────────────────
  # These are PYTHON skills (not ROS nodes). They subscribe to the Redis
  # bus and publish ctl.goal.override / ctl.task.* / etc — they never
  # spawn or own the long-running ROS infrastructure above.
  "goal_router:python3 $HOME/skills/goal_router/skill.py"
  "task_supervisor:python3 $HOME/skills/task_supervisor/skill.py"
  "base_explore:python3 $HOME/skills/base_explore/skill.py"
  "vlm_depth_guide:python3 $HOME/skills/vlm_depth_guide/skill.py"
  # narrator — speaks bus events on /brain/tts. HARNESS_NARRATOR_QUIET=1
  # silences audio without changing the rest of the pipeline. Default is
  # AUDIO ON; the harness `--quiet` flag exports HARNESS_NARRATOR_QUIET=1.
  "narrator:python3 $HOME/skills/narrator/skill.py"
  # Cloud-side ROS nodes (perception_bridge, innate_logger, innate_uninavid,
  # innate_training_node, brain_client) are now part of maurice_bringup.launch.py
  # under with_cloud:=true (default). To run without the cloud bridges:
  #   ros2 launch maurice_bringup maurice_bringup.launch.py with_cloud:=false
  # bt-runner — top-level orchestrator. Loads root.json (which references
  # trial-loop → pick_and_place_loop) and ticks it forever. This is the
  # "high-level task" of putting away all the blocks.
  "bt-runner:env HARNESS_ROOT=$HARNESS_ROOT HARNESS_STATE=$HARNESS_STATE python3 $HOME/skills/bt-runner/skill.py run-tree $HARNESS_ROOT/learning-harness/root.json --max-ticks 5000000 --tick-hz 10 --trace"
)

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

# foxglove: optional, but enabled by default for remote operator visibility.
# The dedicated script owns the launch details and user-facing URL output.
_foxglove_up() {
  bash "$LIB_DIR/foxglove.sh" up || return 1
  local pf="$AGENTS_STATE/foxglove.pid"
  _stack_set foxglove up "pid=$(cat "$pf" 2>/dev/null)"
}

_foxglove_down() {
  bash "$LIB_DIR/foxglove.sh" down || true
  _stack_set foxglove down
}

_foxglove_is_running() {
  local pf="$AGENTS_STATE/foxglove.pid"
  [ -f "$pf" ] && kill -0 "$(cat "$pf")" 2>/dev/null
}

# ---- continuous-planner services ------------------------------------------
#
# Each service is launched detached with output teed to a per-service log file.
# Pidfiles live under $AGENTS_STATE/continuous/<name>.pid. ROS-based services
# are skipped cleanly when `ros2` isn't on PATH (matches obs_bridge behavior).

_continuous_state_dir() { echo "$AGENTS_STATE/continuous"; }
_continuous_pidfile()   { echo "$(_continuous_state_dir)/$1.pid"; }
_continuous_logfile()   { echo "$LOGS_DIR/continuous-$1.log"; }

_continuous_is_running() {
  local name="$1"
  local pf; pf=$(_continuous_pidfile "$name")
  [ -f "$pf" ] || return 1
  kill -0 "$(cat "$pf")" 2>/dev/null
}

_continuous_cmd_for() {
  local target="$1"
  local entry
  for entry in "${CONTINUOUS_SERVICES[@]}"; do
    local n="${entry%%:*}"
    if [ "$n" = "$target" ]; then
      printf '%s' "${entry#*:}"
      return 0
    fi
  done
  return 1
}

_continuous_names() {
  local entry
  for entry in "${CONTINUOUS_SERVICES[@]}"; do
    printf '%s\n' "${entry%%:*}"
  done
}

_continuous_start() {
  local name="$1"
  if _continuous_is_running "$name"; then
    ok "continuous $name: already running (pid=$(cat "$(_continuous_pidfile "$name")"))"
    return 0
  fi
  local cmd
  if ! cmd=$(_continuous_cmd_for "$name"); then
    warn "continuous $name: unknown service"; return 1
  fi
  # ROS-launched services need ros2 on PATH.
  if [[ "$cmd" == ros2\ * ]] && ! have ros2; then
    warn "continuous $name: ros2 not on PATH — skipping (source your ROS 2 setup.bash first)"
    _stack_set "continuous.$name" skipped "ros2 not sourced"
    return 0
  fi
  ensure_dir "$(_continuous_state_dir)" >/dev/null 2>&1 || mkdir -p "$(_continuous_state_dir)"
  local pf; pf=$(_continuous_pidfile "$name")
  local lf; lf=$(_continuous_logfile "$name")
  info "continuous $name: starting"
  # nohup + setsid keeps the child alive after we return.
  ( setsid bash -c "$cmd" >>"$lf" 2>&1 < /dev/null & echo $! > "$pf" )
  sleep 0.4
  if _continuous_is_running "$name"; then
    _stack_set "continuous.$name" up "pid=$(cat "$pf")"
    ok "continuous $name: up (pid=$(cat "$pf"))"
    return 0
  else
    _stack_set "continuous.$name" failed
    err "continuous $name: failed to start — see $lf"
    rm -f "$pf"
    return 1
  fi
}

_continuous_stop() {
  local name="$1"
  local pf; pf=$(_continuous_pidfile "$name")
  if [ ! -f "$pf" ]; then
    warn "continuous $name: not running (no pidfile)"
    _stack_set "continuous.$name" down
    return 0
  fi
  local pid; pid=$(cat "$pf")
  info "continuous $name: stopping (pid=$pid)"
  if kill -0 "$pid" 2>/dev/null; then
    kill "$pid" 2>/dev/null || true
    sleep 1
    kill -0 "$pid" 2>/dev/null && kill -9 "$pid" 2>/dev/null || true
  fi
  rm -f "$pf"
  _stack_set "continuous.$name" down
  ok "continuous $name: stopped"
}

_continuous_up() {
  local rc=0 name
  while IFS= read -r name; do
    _continuous_start "$name" || rc=1
  done < <(_continuous_names)
  return $rc
}

_continuous_down() {
  local name
  while IFS= read -r name; do
    if _continuous_is_running "$name"; then
      _continuous_stop "$name"
    fi
  done < <(_continuous_names)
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
harness up [--no-ros] [--no-foxglove] [--no-agents] [--no-continuous] [<component>]

  Bring up the local stack in dependency order:
    redis (required) -> foxglove (ROS, optional) -> continuous (planner, opt)
      -> agents (optional)

  Options:
    --no-ros        skip foxglove AND ros-based continuous services
    --no-foxglove   skip foxglove_bridge remote visualization
    --no-agents     skip innate-os agents (harness_agent, role_agent)
    --no-continuous skip the continuous-planner services
    <component>     bring up only one of:
                      redis | obs_bridge | foxglove | continuous | agents | <name>
                    where <name> is an agent name OR a continuous service
                    (sysmon, low-ingest, maurice_bringup, goal_router,
                    task_supervisor, base_explore, vlm_depth_guide,
                    narrator, bt-runner).

  Exits 0 even if optional components fail (warning logged). Required components
  (redis) are checked; their failure is reported but does not abort up for the
  remaining components.
EOF
}

cmd_up() {
  local no_ros=0 no_foxglove=0 no_agents=0 no_continuous=0 only=""
  while [ $# -gt 0 ]; do
    case "$1" in
      --no-ros)        no_ros=1; shift ;;
      --no-foxglove)   no_foxglove=1; shift ;;
      --no-agents)     no_agents=1; shift ;;
      --no-continuous) no_continuous=1; shift ;;
      -h|--help)       cmd_up_usage; return 0 ;;
      --) shift; break ;;
      -*) err "unknown flag: $1"; cmd_up_usage; return 2 ;;
      *)  only="$1"; shift ;;
    esac
  done

  if [ -n "$only" ]; then
    case "$only" in
      redis)      _redis_up      || true; return 0 ;;
      obs_bridge) _obs_bridge_up || true; return 0 ;;
      foxglove)   _foxglove_up   || true; return 0 ;;
      continuous) _continuous_up || true; return 0 ;;
      agents)     _agents_up     || true; return 0 ;;
      *)
        # First: is it a continuous service?
        if _continuous_cmd_for "$only" >/dev/null 2>&1; then
          _continuous_start "$only" || true
          return 0
        fi
        # Then: an innate-os agent?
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
  # obs_bridge is now launched by maurice_bringup.launch.py (continuous
  # service "maurice_bringup") so the dedicated _obs_bridge_up call would
  # double-launch the node. The helper is kept so `harness up obs_bridge`
  # can still bring it up standalone (e.g. when running with
  # `maurice_bringup with_obs_bridge:=false`).
  if [ "$no_ros" = 0 ]; then
    _stack_set obs_bridge managed_by_maurice_bringup
  else
    info "obs_bridge: skipped (--no-ros)"
    _stack_set obs_bridge skipped "--no-ros"
  fi
  if [ "$no_ros" = 0 ] && [ "$no_foxglove" = 0 ]; then
    _foxglove_up || warn "foxglove up failed — continuing"
  else
    if [ "$no_ros" = 1 ]; then
      info "foxglove: skipped (--no-ros)"
      _stack_set foxglove skipped "--no-ros"
    else
      info "foxglove: skipped (--no-foxglove)"
      _stack_set foxglove skipped "--no-foxglove"
    fi
  fi
  if [ "$no_continuous" = 0 ]; then
    _continuous_up || warn "one or more continuous services failed — continuing"
  else
    info "continuous: skipped (--no-continuous)"
    while IFS= read -r n; do
      _stack_set "continuous.$n" skipped "--no-continuous"
    done < <(_continuous_names)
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

  Stop the stack in reverse dependency order
  (agents -> continuous -> foxglove -> obs_bridge -> redis).
  Or pass one component name to stop only that.
EOF
}

cmd_down() {
  local only="${1:-}"
  if [ -n "$only" ]; then
    case "$only" in
      -h|--help) cmd_down_usage; return 0 ;;
      redis)      _redis_down;      return 0 ;;
      obs_bridge) _obs_bridge_down; return 0 ;;
      foxglove)   _foxglove_down;   return 0 ;;
      continuous) _continuous_down; return 0 ;;
      agents)     _agents_down;     return 0 ;;
      *)
        if _continuous_cmd_for "$only" >/dev/null 2>&1; then
          _continuous_stop "$only"
          return 0
        fi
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
  _continuous_down
  _foxglove_down
  _obs_bridge_down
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
    obs_bridge)
      local pf="$AGENTS_STATE/obs_bridge.pid"
      if [ -f "$pf" ] && kill -0 "$(cat "$pf")" 2>/dev/null; then
        echo -e "up\t$(cat "$pf")"
      else
        echo -e "not running\t-"
      fi
      ;;
    foxglove)
      local pf="$AGENTS_STATE/foxglove.pid"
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
    continuous.*)
      local name="${comp#continuous.}"
      if _continuous_is_running "$name"; then
        echo -e "up\t$(cat "$(_continuous_pidfile "$name")")"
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
  printf '%-30s %-12s %-18s %s\n' COMPONENT STATE PID/CONTAINER SINCE
  printf '%-30s %-12s %-18s %s\n' "----------" "-----" "-------------" "-----"
  local rows=(redis obs_bridge foxglove)
  while IFS= read -r n; do rows+=("continuous.$n"); done < <(_continuous_names)
  for a in "${INNATE_AGENTS[@]}"; do rows+=("agent.$a"); done
  local row state_pid state pid since
  for row in "${rows[@]}"; do
    state_pid=$(_component_state "$row")
    state=${state_pid%%$'\t'*}
    pid=${state_pid##*$'\t'}
    since=$(_stack_get "$row" since)
    [ -z "$since" ] && since="-"
    printf '%-30s %-12s %-18s %s\n' "$row" "$state" "$pid" "$since"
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
    obs_bridge) tail -n "$tail_n" "$LOGS_DIR/obs_bridge.log" 2>/dev/null || warn "no log yet" ;;
    foxglove)   bash "$LIB_DIR/foxglove.sh" logs "$tail_n" ;;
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

  up      [--no-ros] [--no-foxglove] [--no-agents] [<component>]  bring stack up
  down    [<component>]                           stop one or all
  status                                          per-component table
  restart <component>                             stop+start one
  logs    <component> [--tail N]                  view logs
  agents  <list|start|stop|status>                wrap individual agents

Components: redis, obs_bridge, foxglove, continuous, agents
            (or any continuous service / innate-os agent name).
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
