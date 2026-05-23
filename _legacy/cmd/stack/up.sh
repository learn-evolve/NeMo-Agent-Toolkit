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
CODEX_TMUX_SESSION="${HARNESS_CODEX_TMUX_SESSION:-harness-codex-agent}"

# Innate-os agents the launcher can supervise. Order = startup order.
# Entries here must have a matching .py at $INNATE_OS_DIR/agents/<name>.py —
# otherwise `_agents_up` skips them with a "no entrypoint" warning on every
# boot. Add stubs there or `harness agents-share new <name>` before listing.
INNATE_AGENTS=()
# Optional agents (not auto-started by `harness up`, but addressable via `harness agents`).
OPTIONAL_AGENTS=(watcher_agent voice_agent feedback_daemon frame_cal)
ALL_AGENTS=("${INNATE_AGENTS[@]}" "${OPTIONAL_AGENTS[@]}")

# Continuous services — `harness up` brings EVERYTHING in this list up in order.
#
# Three tiers (per AGENTS.md: LOW skills / MID corrector+tester / HIGH on-demand):
#   LOW  : long-running skills under ~/skills/ plus brain ROS bridge services
#   MID  : long-running ~/agents/ that propose corrections + walk plans
#   HIGH : NOT in this list — `high-planner`, `high-postmortem`, and
#          `high-skill-author` are spawned on demand by low-ingest from
#          contracts/routes.yaml triggers (experiment start, ctl.trial.stop,
#          evt.attempt.failure streaks). They never run continuously.
#
# One-shot skills (observe, reset, boot_announce, arm_move_to_xyz, pick_block,
# inspect_scene, launch_arm_stack, systems_check, online-planner, plan_synth,
# prompt_refine, stuck_recovery, low-executor, come_here, follow_me,
# watch_human_demo, bag-recorder, episode-close, log-stream, data-harvester,
# vlm-labeler, arm_health) are intentionally NOT here — they are invoked
# as BT leaves or wired into the trial lifecycle by low-ingest.
#
# Each entry: "<name>:<launch-cmd>". Spaces in the cmd are OK.
CONTINUOUS_SERVICES=(
  # ─── LOW tier: bus + supervision ──────────────────────────────────────
  # sysmon must come FIRST so it can resurrect anything else that dies.
  "sysmon:env HARNESS_ROOT=$HARNESS_ROOT HARNESS_STATE=$HARNESS_STATE python3 $HOME/skills/sysmon/skill.py"
  # low-ingest owns Redis fan-out. Supervised, not a BT leaf, so tree
  # termination cannot accidentally kill the bus router.
  "low-ingest:env HARNESS_ROOT=$HARNESS_ROOT HARNESS_STATE=$HARNESS_STATE HARNESS_INGEST_ENABLE_SUBPROCESS=${HARNESS_INGEST_ENABLE_SUBPROCESS:-1} python3 $HOME/skills/low-ingest/skill.py start"

  # ─── LOW tier: voice in/out ──────────────────────────────────────────
  # voice_router (STT → bus) MUST be alive before behavior-tree-runner waits for the
  # first verbal task.
  "voice_router:env HARNESS_ROOT=$HARNESS_ROOT HARNESS_STATE=$HARNESS_STATE python3 $HOME/skills/voice_router/skill.py"
  # Dedicated narration shim. This keeps short spoken/log summaries from
  # blocking behind BT/OE planning calls on the main llm-shim. If an Anthropic
  # API key is present it uses the real Anthropic backend; otherwise it still
  # gives narration a separate local Codex-backed queue with the Haiku model id.
  "narrator-llm-shim:bash -lc 'BACKEND=\"\${HARNESS_NARRATOR_SHIM_BACKEND:-}\"; if [ -z \"\$BACKEND\" ]; then if [ -n \"\${ANTHROPIC_API_KEY:-}\" ]; then BACKEND=anthropic; else BACKEND=codex; fi; fi; exec \"\$HARNESS_ROOT/bin/llm-shim\" --host \"\${HARNESS_NARRATOR_SHIM_HOST:-127.0.0.1}\" --port \"\${HARNESS_NARRATOR_SHIM_PORT:-11436}\" --default-model \"\${HARNESS_NARRATOR_MODEL:-claude-haiku-4-5}\" --budget-usd \"\${HARNESS_NARRATOR_SHIM_BUDGET_USD:-1.0}\" --backend \"\$BACKEND\"'"
  # narrator (bus → /brain/tts). HARNESS_NARRATOR_QUIET=1 silences audio
  # without changing the rest of the pipeline. Default is AUDIO ON; the
  # `harness start --quiet` flag exports HARNESS_NARRATOR_QUIET=1.
  "narrator:env HARNESS_NARRATOR_SHIM_URL=${HARNESS_NARRATOR_SHIM_URL:-http://127.0.0.1:11436/v1/chat/completions} HARNESS_NARRATOR_MODEL=${HARNESS_NARRATOR_MODEL:-claude-haiku-4-5} python3 $HOME/skills/narrator/skill.py"
  # Innate brain layer. brain_client subscribes to /brain/tts and owns the
  # cloud/app-facing agent and skill services; input_manager publishes
  # /brain/chat_in for voice_router when microphone/STT credentials are present.
  "brain_client:ros2 launch brain_client brain_client.launch.py"
  "input_manager:ros2 launch brain_client input_manager.launch.py"

  # Safe ROS sensor bringup: stereo camera + perception only. No arm driver,
  # no planner, no task_filter /arm_goal bridge, no cloud task stack.
  "maurice_sensors:ros2 launch maurice_bringup maurice_bringup.launch.py with_arm:=false with_planner:=false with_task_filter:=false with_arm_camera:=false with_multi_yolo:=false with_cloud:=false with_behavior_server:=false"

  # ─── LOW tier: innate suite (ROS) ────────────────────────────────────
  # One launch covers everything ROS-side the harness needs:
  #   robot_state_publisher, bringup_core, lidar, main_camera, stereo_depth,
  #   arm_core, seg_localize_track, task_filter_node, arm_controller,
  #   arm_command_mux,
  #   obs_bridge, and local manipulation_server (/behavior/execute). Cloud
  #   bridges stay off in the harness default path; launch maurice_bringup
  #   directly with with_cloud:=true when remote bridge nodes are wanted.
  # Override at boot by passing launch args, e.g.
  #   ros2 launch maurice_bringup maurice_bringup.launch.py \
  #     task_prompt:='find a red cup' with_yolo:=true with_cloud:=false
  "maurice_bringup:ros2 launch maurice_bringup maurice_bringup.launch.py with_behavior_server:=true with_cloud:=false"

  # ─── LOW tier: harness/robot boundary ────────────────────────────────
  # brain_harness_bridge is the only supported harness -> ROS control
  # facade. It projects Redis ctl.task.set / ctl.goal.override into
  # /task/prompt, /crate_pose, /arm_goal, and /arm_goal_override_active.
  "brain_harness_bridge:ros2 run brain_harness_bridge harness_bridge_node.py"

  # ─── LOW tier: harness continuous planner ────────────────────────────
  # PYTHON skills subscribe to the Redis bus and publish ctl.goal.override /
  # ctl.task.* events. They do not reach into ROS packages directly.
  "task_supervisor:python3 $HOME/skills/task_supervisor/skill.py"
  "base_explore:python3 $HOME/skills/base_explore/skill.py"
  "vlm_depth_guide:python3 $HOME/skills/vlm_depth_guide/skill.py"
  # preset_executor: turns `ctl.arm.focus_preset` (a named joint-space
  # preset + TTL) into a stream of Cartesian goals on
  # `/arm_goal`. Backend-agnostic — drives both
  # arm_controller and sampling_controller through the preset's keypoints
  # via FK. Needed for the `arm_goto_preset` BT skill to function on the
  # sampling backend (arm_controller also gets the focus_preset bias
  # directly, but this daemon is required to translate keypoints to
  # cartesian goals).
  "preset_executor:python3 $HOME/skills/preset_executor/skill.py serve"
  # arm_mux: MPPI cost-composition registry (shadow mode in v1). Tracks
  # ctl.arm.contribute publications from arm_goto_preset and any other
  # opt-in contributors, broadcasts evt.arm.contributions for telemetry.
  # Required for the contribute-channel half of the preset bias path.
  "arm_mux:env HARNESS_ROOT=$HARNESS_ROOT HARNESS_STATE=$HARNESS_STATE python3 $HOME/skills/arm_mux/skill.py"
  # vlm_detection_critic: continuous VLM validation of YOLO detections
  # across left/right/wrist streams. Republishes corrected `_vlm` mirror
  # topics at ~5 Hz; saturated worker keeps the correction table fresh.
  # Advisory in spirit — consumers opt in by switching to `_vlm` topics.
  "vlm_detection_critic:python3 $HOME/skills/vlm_detection_critic/skill.py"
  # scene_critic: clinical 5 Hz wrist-scene critic. Pairs the raw wrist
  # frame with YOLO's annotated debug frame and POSTs both to llm-shim
  # for a strict-JSON workspace description + per-detection corrections.
  # Bypasses the chatty brain node. Publishes evt.scene.wrist.detailed.
  "scene_critic:env HARNESS_ROOT=$HARNESS_ROOT HARNESS_STATE=$HARNESS_STATE python3 $HOME/skills/scene_critic/skill.py"
  # look_around_inspector bridges the arm controller's LOOK_AROUND state
  # to the inspect_scene VLM critic. Bus-only — no ROS dependency.
  # Debounced so re-emits during a still-running call are no-ops.
  "look_around_inspector:env HARNESS_ROOT=$HARNESS_ROOT HARNESS_STATE=$HARNESS_STATE python3 $HOME/skills/look_around_inspector/skill.py"
  # bt_refine_bridge closes the test → trial → postmortem → bt-author
  # loop. Subscribes to evt.postmortem.complete; when proposal.diff is
  # non-empty, fires ctl.bt-author.request and saves the patched tree
  # under trees/proposed/. Never auto-promotes.
  "bt_refine_bridge:env HARNESS_ROOT=$HARNESS_ROOT HARNESS_STATE=$HARNESS_STATE python3 $HOME/skills/bt_refine_bridge/skill.py serve"

  # ─── MID tier: corrector + tester (both `serve` mode) ────────────────
  # mid-corrector: rolling local-shim proposer on obs.proprio +
  # ctl.trial.result + evt.log — publishes ctl.plan.amend when warranted.
  # `serve` subscribes to the relevant channels; forced-tool-use for
  # structured output (propose_amend or skip_tick). Never blocks LOW.
  "mid-corrector:env HARNESS_ROOT=$HARNESS_ROOT HARNESS_STATE=$HARNESS_STATE python3 $HOME/agents/mid-corrector/agent.py serve"
  # mid-skill-tester: trial result observer in continuous mode. Its `run`
  # mode executes PlanResponse skill_chain steps through local ~/skills.
  "mid-skill-tester:env HARNESS_ROOT=$HARNESS_ROOT HARNESS_STATE=$HARNESS_STATE python3 $HOME/agents/mid-skill-tester/agent.py serve"

  # ─── LOW tier: BT engine + author responder ──────────────────────────
  # Dedicated BT/OE planning shim. This keeps prompt_refine/plan_synth from
  # competing with VLM critics, mid-corrector, or narration on the default
  # shim. behavior-tree-runner exports HARNESS_OE_API_BASE to this endpoint.
  "planner-llm-shim:bash -lc 'exec \"\$HARNESS_ROOT/bin/llm-shim\" --host \"\${HARNESS_PLANNER_SHIM_HOST:-127.0.0.1}\" --port \"\${HARNESS_PLANNER_SHIM_PORT:-11437}\" --default-model \"\${HARNESS_OE_MODEL:-\${HARNESS_REASONING_MODEL:-gpt-5.4-mini}}\" --budget-usd \"\${HARNESS_PLANNER_SHIM_BUDGET_USD:-5.0}\" --backend \"\${HARNESS_PLANNER_SHIM_BACKEND:-codex}\"'"
  # bt-author runs BEFORE behavior-tree-runner so the first patch-proposal request
  # from a postmortem finds a listener (Redis pubsub has no buffer; a late
  # subscriber misses the message). v1 = deterministic no-op stub; v2
  # wires the LLM shim for low-cost edits or structural rewrites.
  "bt-author:env HARNESS_ROOT=$HARNESS_ROOT HARNESS_STATE=$HARNESS_STATE python3 $HOME/skills/bt-author/skill.py serve"
  # behavior-tree-runner — top-level orchestrator. Loads root.json and ticks it forever.
  "behavior-tree-runner:env HARNESS_ROOT=$HARNESS_ROOT HARNESS_STATE=$HARNESS_STATE HARNESS_OE_API_BASE=${HARNESS_OE_API_BASE:-http://127.0.0.1:11437/v1} python3 $HOME/skills/behavior-tree-runner/skill.py run-tree $HARNESS_ROOT/trees/root.json --max-ticks 5000000 --tick-hz 10 --trace"
)

# Services in this set can cause robot motion directly, launch controllers, or
# drive task execution that can hand off to motion. They are never started by a
# plain `harness up`; use `harness up --with-motion` or start one explicitly.
MOTION_CONTINUOUS_SERVICES=(
  sysmon
  maurice_bringup
  brain_harness_bridge
  task_supervisor
  base_explore
  preset_executor
  arm_mux
  vlm_depth_guide
  vlm_detection_critic
  scene_critic
  look_around_inspector
  bt_refine_bridge
  mid-corrector
  mid-skill-tester
  bt-author
  behavior-tree-runner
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

# codex-agent: persistent full-permission Codex tmux session.
_codex_agent_up() {
  bash "$LIB_DIR/codex_agent.sh" up || return 1
  local pf="$AGENTS_STATE/codex-agent.pid"
  _stack_set codex_agent up "pid=$(cat "$pf" 2>/dev/null)"
}

_codex_agent_down() {
  bash "$LIB_DIR/codex_agent.sh" down || true
  _stack_set codex_agent down
}

_codex_agent_is_running() {
  local pf="$AGENTS_STATE/codex-agent.pid"
  [ -f "$pf" ] && kill -0 "$(cat "$pf")" 2>/dev/null
}

# llm-shim: local OpenAI-compatible HTTP server that uses the selected LLM backend.
# Required by vlm_depth_guide and any skill that POSTs to the shim's
# /v1/chat/completions endpoint (default http://127.0.0.1:11435). Brought up
# alongside redis so VLM-calling continuous services find it ready.
_llm_shim_up() {
  bash "$LIB_DIR/llm_shim.sh" up || return 1
  local pf="$AGENTS_STATE/llm-shim.pid"
  _stack_set llm_shim up "pid=$(cat "$pf" 2>/dev/null)"
}

_llm_shim_down() {
  bash "$LIB_DIR/llm_shim.sh" down || true
  _stack_set llm_shim down
}

_llm_shim_is_running() {
  local pf="$AGENTS_STATE/llm-shim.pid"
  [ -f "$pf" ] && kill -0 "$(cat "$pf")" 2>/dev/null
}

# Validate ROS 2 is sourced. Warns (not fatal) so --no-ros installs still work.
_ros_validate() {
  if have ros2; then
    ok "ros2: on PATH ($(command -v ros2))"
    return 0
  fi
  warn "ros2: not on PATH — ROS-based continuous services (maurice_bringup) will skip"
  warn "       fix: source /opt/ros/humble/setup.bash && source $HARNESS_ROOT/env.sh"
  return 1
}

# ---- continuous-planner services ------------------------------------------
#
# Each service is launched detached with output teed to a per-service log file.
# Pidfiles live under $AGENTS_STATE/continuous/<name>.pid. ROS-based services
# are skipped cleanly when `ros2` isn't on PATH (matches obs_bridge behavior).

_continuous_state_dir() { echo "$AGENTS_STATE/continuous"; }
_continuous_pidfile()   { echo "$(_continuous_state_dir)/$1.pid"; }
_continuous_logfile()   { echo "$LOGS_DIR/continuous-$1.log"; }
_continuous_tmux_script() { echo "$(_continuous_state_dir)/$1.tmux.sh"; }
_log_monitor_window() { echo "${HARNESS_LOG_TMUX_WINDOW:-stack-logs}"; }
_log_monitor_logfile() { echo "$LOGS_DIR/stack-live.log"; }
_log_monitor_script() { echo "$AGENTS_STATE/stack-logs.tmux.sh"; }

_continuous_tmux_window_exists() {
  local name="$1"
  have tmux || return 1
  tmux has-session -t "$CODEX_TMUX_SESSION" 2>/dev/null || return 1
  tmux list-windows -t "$CODEX_TMUX_SESSION" -F '#{window_name}' 2>/dev/null | grep -Fxq "$name"
}

_continuous_tmux_pane_pid() {
  local name="$1"
  have tmux || return 1
  tmux display-message -p -t "$CODEX_TMUX_SESSION:$name" '#{pane_pid}' 2>/dev/null || true
}

_continuous_is_running() {
  local name="$1"
  if [ "$name" = "behavior-tree-runner" ] && _continuous_tmux_window_exists "$name"; then
    return 0
  fi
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
    local name="${entry%%:*}"
    if [ "${HARNESS_UP_WITH_MOTION:-0}" = "1" ] && [ "$name" = "maurice_sensors" ]; then
      continue
    fi
    if [ "${HARNESS_UP_WITH_MOTION:-0}" != "1" ] && _is_motion_continuous "$name"; then
      continue
    fi
    printf '%s\n' "$name"
  done
}

_all_continuous_names() {
  local entry
  for entry in "${CONTINUOUS_SERVICES[@]}"; do
    printf '%s\n' "${entry%%:*}"
  done
}

_is_motion_continuous() {
  local name="$1" item
  for item in "${MOTION_CONTINUOUS_SERVICES[@]}"; do
    [ "$item" = "$name" ] && return 0
  done
  return 1
}

_continuous_start() {
  local name="$1"
  if _continuous_is_running "$name"; then
    local running_pid
    running_pid="$(cat "$(_continuous_pidfile "$name")" 2>/dev/null || true)"
    ok "continuous $name: already running (pid=${running_pid:-tmux})"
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
  if [ "$name" = "behavior-tree-runner" ]; then
    _continuous_start_tmux "$name" "$cmd" "$pf" "$lf"
    return $?
  fi
  info "continuous $name: starting"
  # nohup + setsid keeps the child alive after we return.
  ( setsid bash -c "$cmd" >>"$lf" 2>&1 < /dev/null & echo $! > "$pf" )
  # Startup probe: wait up to CONTINUOUS_STARTUP_PROBE_S seconds, rechecking
  # every 0.5s, before declaring success. Many skills connect to Redis on
  # startup; if Redis is down they exit FATAL within 1–5s. A short fixed
  # sleep (the old 0.4s) lets those zombies slip past as "up" and lie to
  # `harness up: complete`. The probe makes the result honest.
  local probe="${CONTINUOUS_STARTUP_PROBE_S:-4}"
  local waited=0
  while [ "$waited" -lt "$probe" ]; do
    sleep 0.5
    waited=$((waited + 1))
    if ! _continuous_is_running "$name"; then
      _stack_set "continuous.$name" failed
      err "continuous $name: died ${waited}.5s after launch — see $lf"
      rm -f "$pf"
      return 1
    fi
  done
  _stack_set "continuous.$name" up "pid=$(cat "$pf")"
  ok "continuous $name: up (pid=$(cat "$pf"))"
  return 0
}

_continuous_start_tmux() {
  local name="$1" cmd="$2" pf="$3" lf="$4"
  have tmux || {
    warn "continuous $name: tmux not on PATH — falling back to detached shell"
    info "continuous $name: starting"
    ( setsid bash -c "$cmd" >>"$lf" 2>&1 < /dev/null & echo $! > "$pf" )
    sleep 1
    _continuous_is_running "$name" || {
      _stack_set "continuous.$name" failed
      err "continuous $name: failed to start — see $lf"
      rm -f "$pf"
      return 1
    }
    _stack_set "continuous.$name" up "pid=$(cat "$pf")"
    ok "continuous $name: up (pid=$(cat "$pf"))"
    return 0
  }

  tmux set-environment -g PATH "$PATH" 2>/dev/null || true
  tmux set-environment -g PYTHONPATH "${PYTHONPATH:-}" 2>/dev/null || true
  tmux set-environment -g HARNESS_ROOT "$HARNESS_ROOT" 2>/dev/null || true
  tmux set-environment -g HARNESS_STATE "$HARNESS_STATE" 2>/dev/null || true
  tmux set-environment -g HARNESS_SKILLS_ROOT "$HARNESS_SKILLS_ROOT" 2>/dev/null || true
  tmux set-environment -g HARNESS_AGENTS_ROOT "$HARNESS_AGENTS_ROOT" 2>/dev/null || true
  tmux set-environment -g INNATE_OS_ROOT "$INNATE_OS_ROOT" 2>/dev/null || true
  tmux set-environment -g ROS_WS_PATH "${ROS_WS_PATH:-$INNATE_OS_ROOT/ros2_ws}" 2>/dev/null || true

  if ! tmux has-session -t "$CODEX_TMUX_SESSION" 2>/dev/null; then
    _codex_agent_up || {
      warn "continuous $name: codex tmux session unavailable — falling back to detached shell"
      info "continuous $name: starting"
      ( setsid bash -c "$cmd" >>"$lf" 2>&1 < /dev/null & echo $! > "$pf" )
      sleep 1
      _continuous_is_running "$name" || {
        _stack_set "continuous.$name" failed
        err "continuous $name: failed to start — see $lf"
        rm -f "$pf"
        return 1
      }
      _stack_set "continuous.$name" up "pid=$(cat "$pf")"
      ok "continuous $name: up (pid=$(cat "$pf"))"
      return 0
    }
  fi

  if _continuous_tmux_window_exists "$name"; then
    local pane_pid; pane_pid=$(_continuous_tmux_pane_pid "$name")
    [ -n "$pane_pid" ] && printf '%s\n' "$pane_pid" > "$pf"
    _stack_set "continuous.$name" up "tmux=$CODEX_TMUX_SESSION:$name pid=${pane_pid:-tmux}"
    ok "continuous $name: already running in tmux ($CODEX_TMUX_SESSION:$name)"
    return 0
  fi

  local script; script=$(_continuous_tmux_script "$name")
  cat > "$script" <<EOF
#!/usr/bin/env bash
set -euo pipefail
if [ -f "$HARNESS_ROOT/env.sh" ]; then
  # shellcheck disable=SC1091
  . "$HARNESS_ROOT/env.sh"
fi
cd "$HARNESS_ROOT"
exec $cmd
EOF
  chmod +x "$script"
  : > "$lf"

  info "continuous $name: starting in tmux ($CODEX_TMUX_SESSION:$name)"
  tmux new-window -d -t "$CODEX_TMUX_SESSION" -n "$name" -c "$HARNESS_ROOT" "$script"
  tmux pipe-pane -o -t "$CODEX_TMUX_SESSION:$name" "cat >> '$lf'"
  sleep 1
  local pane_pid; pane_pid=$(_continuous_tmux_pane_pid "$name")
  [ -n "$pane_pid" ] && printf '%s\n' "$pane_pid" > "$pf"
  if _continuous_is_running "$name"; then
    _stack_set "continuous.$name" up "tmux=$CODEX_TMUX_SESSION:$name pid=${pane_pid:-tmux}"
    ok "continuous $name: up in tmux ($CODEX_TMUX_SESSION:$name pid=${pane_pid:-tmux})"
    return 0
  fi
  _stack_set "continuous.$name" failed
  err "continuous $name: failed to start in tmux — see $lf"
  rm -f "$pf"
  return 1
}

_continuous_stop() {
  local name="$1"
  if [ "$name" = "behavior-tree-runner" ] && _continuous_tmux_window_exists "$name"; then
    info "continuous $name: stopping tmux window ($CODEX_TMUX_SESSION:$name)"
    tmux kill-window -t "$CODEX_TMUX_SESSION:$name" 2>/dev/null || true
    rm -f "$(_continuous_pidfile "$name")"
    _stack_set "continuous.$name" down
    ok "continuous $name: stopped"
    return 0
  fi
  local pf; pf=$(_continuous_pidfile "$name")
  if [ ! -f "$pf" ]; then
    warn "continuous $name: not running (no pidfile)"
    _stack_set "continuous.$name" down
    return 0
  fi
  local pid; pid=$(cat "$pf")
  info "continuous $name: stopping (pid=$pid)"
  if kill -0 "$pid" 2>/dev/null; then
    kill -- "-$pid" 2>/dev/null || kill "$pid" 2>/dev/null || true
    sleep 1
    kill -0 "$pid" 2>/dev/null && kill -9 -- "-$pid" 2>/dev/null || true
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
  done < <(_all_continuous_names)
}

_log_monitor_is_running() {
  local win; win=$(_log_monitor_window)
  have tmux || return 1
  tmux has-session -t "$CODEX_TMUX_SESSION" 2>/dev/null || return 1
  tmux list-windows -t "$CODEX_TMUX_SESSION" -F '#{window_name}' 2>/dev/null | grep -Fxq "$win"
}

_log_monitor_start() {
  local win; win=$(_log_monitor_window)
  local lf; lf=$(_log_monitor_logfile)
  local script; script=$(_log_monitor_script)

  have tmux || {
    warn "log monitor: tmux not on PATH — skipping aggregate log window"
    return 1
  }
  if ! tmux has-session -t "$CODEX_TMUX_SESSION" 2>/dev/null; then
    _codex_agent_up || {
      warn "log monitor: codex tmux session unavailable — skipping"
      return 1
    }
  fi
  if _log_monitor_is_running; then
    ok "log monitor: already running in tmux ($CODEX_TMUX_SESSION:$win)"
    return 0
  fi

  mkdir -p "$LOGS_DIR" "$AGENTS_STATE"
  cat > "$script" <<EOF
#!/usr/bin/env bash
set -euo pipefail
LOGS_DIR="$LOGS_DIR"
cd "$HARNESS_ROOT"
printf '[stack-logs] streaming %s/*.log (Ctrl-b d detaches tmux)\\n' "\$LOGS_DIR"
while true; do
  mapfile -t files < <(find "\$LOGS_DIR" -maxdepth 1 -type f -name '*.log' | sort)
  if [ "\${#files[@]}" -eq 0 ]; then
    sleep 1
    continue
  fi
  timeout 10 tail -n 0 -F "\${files[@]}" || true
done
EOF
  chmod +x "$script"
  : > "$lf"
  info "log monitor: starting in tmux ($CODEX_TMUX_SESSION:$win)"
  tmux new-window -d -t "$CODEX_TMUX_SESSION" -n "$win" -c "$HARNESS_ROOT" "$script"
  tmux pipe-pane -o -t "$CODEX_TMUX_SESSION:$win" "cat >> '$lf'"
  _stack_set log_monitor up "tmux=$CODEX_TMUX_SESSION:$win log=$lf"
  ok "log monitor: streaming stack logs to tmux=$CODEX_TMUX_SESSION:$win and $lf"
}

_log_monitor_stop() {
  local win; win=$(_log_monitor_window)
  if _log_monitor_is_running; then
    info "log monitor: stopping tmux window ($CODEX_TMUX_SESSION:$win)"
    tmux kill-window -t "$CODEX_TMUX_SESSION:$win" 2>/dev/null || true
  fi
  _stack_set log_monitor down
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
harness up [--with-motion] [--no-ros] [--no-foxglove] [--no-agents] [--no-continuous] [--wait-ready [--wait-ready-timeout N]] [<component>]

  Bring up the local stack in dependency order:
    redis (required) -> foxglove (ROS, optional) -> continuous (safe by default)
      -> agents (optional)

  Options:
    --with-motion   also start motion-capable continuous services
                    (maurice_bringup, brain_harness_bridge, task stack,
                    planners, BT runner)
    --no-ros        skip foxglove AND ros-based continuous services
    --no-foxglove   skip foxglove_bridge remote visualization
    --no-agents     skip innate-os agents (harness_agent, role_agent)
    --no-continuous skip the continuous-planner services
    <component>     bring up only one of:
                      redis | obs_bridge | foxglove | codex-agent | log-monitor | continuous | agents | <name>
                    where <name> is an agent name OR a continuous service
                    (sysmon, low-ingest, voice_router, maurice_bringup,
                    brain_harness_bridge, task_supervisor, base_explore,
                    vlm_depth_guide, narrator, brain_client, input_manager,
                    bt-author, behavior-tree-runner).

  Exits 0 even if optional components fail (warning logged). Required components
  (redis) are checked; their failure is reported but does not abort up for the
  remaining components.
EOF
}

cmd_up() {
  local no_ros=0 no_foxglove=0 no_agents=0 no_continuous=0 no_llm_shim=0 no_codex_agent=0 only=""
  local wait_ready=0 wait_ready_timeout=120
  export HARNESS_UP_WITH_MOTION="${HARNESS_UP_WITH_MOTION:-0}"
  while [ $# -gt 0 ]; do
    case "$1" in
      --with-motion)   HARNESS_UP_WITH_MOTION=1; shift ;;
      --no-ros)        no_ros=1; shift ;;
      --no-foxglove)   no_foxglove=1; shift ;;
      --no-codex-agent) no_codex_agent=1; shift ;;
      --no-llm-shim) no_llm_shim=1; shift ;;
      --no-agents)     no_agents=1; shift ;;
      --no-continuous) no_continuous=1; shift ;;
      --wait-ready)    wait_ready=1; shift ;;
      --wait-ready-timeout) wait_ready_timeout="${2:-120}"; shift 2 ;;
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
      codex-agent|codex_agent) _codex_agent_up || true; return 0 ;;
      log-monitor|log_monitor|stack-logs|stack_logs) _log_monitor_start || true; return 0 ;;
      llm-shim|llm_shim|codex-shim|codex_shim) _llm_shim_up || true; return 0 ;;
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

  # Wait for redis to actually accept connections before launching skills that
  # depend on it. Without this gate the python skills fire before the Redis
  # container's PING is answered, FATAL-out on ConnectionError, and die
  # within seconds — leaving `harness up: complete` to lie about success.
  # Default 90s: on cold boot dockerd may still be loading containers and the
  # network/DNS may take 30-60s to settle, even with After=docker.service.
  if [ "$no_continuous" = 0 ]; then
    local _r_wait="${HARNESS_REDIS_WAIT_S:-90}"
    local _r_elapsed=0
    info "redis: waiting up to ${_r_wait}s for ping"
    while [ "$_r_elapsed" -lt "$_r_wait" ]; do
      if redis-cli -h 127.0.0.1 -p 6379 ping >/dev/null 2>&1; then
        ok "redis: ping ok after ${_r_elapsed}s"
        break
      fi
      sleep 1
      _r_elapsed=$((_r_elapsed + 1))
    done
    if [ "$_r_elapsed" -ge "$_r_wait" ]; then
      warn "redis: never pinged — continuous services will likely die FATAL on startup"
    fi
  fi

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
  if [ "$no_llm_shim" = 0 ]; then
    _llm_shim_up || warn "llm-shim up failed — VLM-calling skills (vlm_depth_guide, vlm-labeler) will degrade"
  else
    info "llm-shim: skipped (--no-llm-shim)"
    _stack_set llm_shim skipped "--no-llm-shim"
  fi
  if [ "$no_codex_agent" = 0 ]; then
    _codex_agent_up || warn "codex-agent up failed — persistent Codex tmux shell unavailable"
    _log_monitor_start || warn "log monitor failed — per-service logs are still written under $LOGS_DIR"
  else
    info "codex-agent: skipped (--no-codex-agent)"
    _stack_set codex_agent skipped "--no-codex-agent"
    _stack_set log_monitor skipped "--no-codex-agent"
  fi
  if [ "$no_ros" = 0 ]; then
    _ros_validate || true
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
    # High-tier reasoning agents (postmortem / planner / skill-author) are
    # spawn-eligible whenever continuous services are up — motion is a
    # SEPARATE axis. Use --no-agents to disable spawning entirely.
    if [ "$no_agents" = 0 ]; then
      export HARNESS_INGEST_ENABLE_SUBPROCESS=1
    else
      export HARNESS_INGEST_ENABLE_SUBPROCESS=0
    fi
    if [ "$HARNESS_UP_WITH_MOTION" = "1" ]; then
      info "continuous: starting safe + motion services (--with-motion)"
    else
      info "continuous: starting listen/log services only (use --with-motion for robot task stack)"
    fi
    _continuous_up || warn "one or more continuous services failed — continuing"
  else
    info "continuous: skipped (--no-continuous)"
    while IFS= read -r n; do
      _stack_set "continuous.$n" skipped "--no-continuous"
    done < <(_all_continuous_names)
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
  if [ "$wait_ready" = 1 ]; then
    info "harness up: --wait-ready — gating on boot-ready (${wait_ready_timeout}s)"
    cmd_boot_ready --timeout "$wait_ready_timeout"
    return $?
  fi
  return 0
}

# ---- subcommand: down -----------------------------------------------------

cmd_down_usage() {
  cat >&2 <<'EOF'
harness down [<component>]

  Stop the stack in reverse dependency order
  (agents -> continuous -> log-monitor -> foxglove -> obs_bridge -> redis).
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
      codex-agent|codex_agent) _codex_agent_down; return 0 ;;
      log-monitor|log_monitor|stack-logs|stack_logs) _log_monitor_stop; return 0 ;;
      llm-shim|llm_shim|codex-shim|codex_shim) _llm_shim_down; return 0 ;;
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
  _log_monitor_stop
  _foxglove_down
  _llm_shim_down
  _codex_agent_down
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
      elif have redis-cli && redis-cli -h 127.0.0.1 -p 6379 ping >/dev/null 2>&1; then
        echo -e "up\t127.0.0.1:6379"
      else
        echo -e "not running\t-"
      fi
      ;;
    obs_bridge)
      local pf="$AGENTS_STATE/obs_bridge.pid"
      if [ -f "$pf" ] && kill -0 "$(cat "$pf")" 2>/dev/null; then
        echo -e "up\t$(cat "$pf")"
      elif pid=$(pgrep -f '/obs_bridge/obs_bridge_node\b|obs_bridge_node --ros-args' 2>/dev/null | head -n 1) && [ -n "$pid" ]; then
        printf '%s\n' "$pid" > "$pf" 2>/dev/null || true
        echo -e "up\t$pid"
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
    codex_agent)
      if _codex_agent_is_running; then
        local pf="$AGENTS_STATE/codex-agent.pid"
        echo -e "up\t$(cat "$pf" 2>/dev/null || echo tmux)"
      else
        echo -e "not running\t-"
      fi
      ;;
    llm_shim)
      local pf="$AGENTS_STATE/llm-shim.pid"
      if [ -f "$pf" ] && kill -0 "$(cat "$pf")" 2>/dev/null; then
        echo -e "up\t$(cat "$pf")"
      else
        echo -e "not running\t-"
      fi
      ;;
    log_monitor)
      if _log_monitor_is_running; then
        echo -e "up\t$CODEX_TMUX_SESSION:$(_log_monitor_window)"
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
        local pid
        pid="$(cat "$(_continuous_pidfile "$name")" 2>/dev/null || true)"
        echo -e "up\t${pid:-tmux}"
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
  local rows=(redis obs_bridge foxglove codex_agent llm_shim log_monitor)
  while IFS= read -r n; do rows+=("continuous.$n"); done < <(_all_continuous_names)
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

# ---- subcommand: boot-ready -----------------------------------------------
#
# Blocking readiness gate used by the systemd bringup. Polls every 2s until
# every required component is healthy or the timeout expires.
#
# "Healthy" means:
#   - redis: `redis-cli ping` succeeds
#   - each CONTINUOUS_SERVICES daemon (filtered by motion mode): its tracked
#     pid (pidfile or stack.json) is still alive (kill -0). This is exactly
#     the liveness check sysmon uses to decide whether to restart a daemon,
#     so it's the same source of truth.
#
# Exits:
#   0 — all green (bus + every required CONTINUOUS daemon alive)
#   1 — one or more daemons in PARTIAL state at exit (some never came up;
#       script returned because the caller explicitly asked once-shot)
#   2 — TIMEOUT (waited the full --timeout window; not all green)

cmd_boot_ready_usage() {
  cat >&2 <<'EOF'
harness boot-ready [--timeout N] [--interval S] [--with-motion] [--once]

  Block until every required component is healthy, or timeout.

  Options:
    --timeout N      total seconds to wait (default: 120)
    --interval S     poll interval seconds (default: 2)
    --with-motion    require motion-capable continuous services too
                     (default: same set as `harness up` without --with-motion)
    --once           single non-blocking check; print status and exit
                     (0 all-green, 1 partial — never 2)

  Exit:
    0 = all required components healthy
    1 = partial (some still down) when --once
    2 = timeout
EOF
}

_boot_ready_required_names() {
  # Use the same filter as `_continuous_names` (respects HARNESS_UP_WITH_MOTION).
  _continuous_names
}

_boot_ready_check_redis() {
  if have redis-cli && redis-cli -h 127.0.0.1 -p 6379 ping >/dev/null 2>&1; then
    return 0
  fi
  return 1
}

# Print a one-line status: returns 0 if all green, 1 otherwise. Prints a
# per-component glyph table to stderr.
_boot_ready_snapshot() {
  local quiet="${1:-0}"
  local all_green=0  # 0 = green, 1 = not yet
  local name pid alive
  # ── bus ────────────────────────────────────────────────────────────
  if _boot_ready_check_redis; then
    [ "$quiet" = 1 ] || printf '  [%s] %-30s %s\n' "OK" "redis" "ping ok" >&2
  else
    [ "$quiet" = 1 ] || printf '  [%s] %-30s %s\n' "..." "redis" "no ping" >&2
    all_green=1
  fi
  # ── continuous daemons ─────────────────────────────────────────────
  while IFS= read -r name; do
    if _continuous_is_running "$name"; then
      pid="$(cat "$(_continuous_pidfile "$name")" 2>/dev/null || true)"
      [ "$quiet" = 1 ] || printf '  [%s] %-30s pid=%s\n' "OK" "continuous.$name" "${pid:-tmux}" >&2
    else
      [ "$quiet" = 1 ] || printf '  [%s] %-30s %s\n' "..." "continuous.$name" "not running" >&2
      all_green=1
    fi
  done < <(_boot_ready_required_names)
  return $all_green
}

cmd_boot_ready() {
  local timeout=120 interval=2 once=0
  export HARNESS_UP_WITH_MOTION="${HARNESS_UP_WITH_MOTION:-0}"
  while [ $# -gt 0 ]; do
    case "$1" in
      --timeout)  timeout="${2:-120}"; shift 2 ;;
      --interval) interval="${2:-2}";  shift 2 ;;
      --with-motion) HARNESS_UP_WITH_MOTION=1; shift ;;
      --once)     once=1; shift ;;
      -h|--help)  cmd_boot_ready_usage; return 0 ;;
      *) err "unknown flag: $1"; cmd_boot_ready_usage; return 2 ;;
    esac
  done

  if [ "$once" = 1 ]; then
    info "boot-ready: one-shot snapshot"
    if _boot_ready_snapshot 0; then
      ok "boot-ready: all green"
      return 0
    fi
    warn "boot-ready: partial (some components not up)"
    return 1
  fi

  local elapsed=0
  info "boot-ready: polling every ${interval}s up to ${timeout}s (motion=$HARNESS_UP_WITH_MOTION)"
  while [ "$elapsed" -lt "$timeout" ]; do
    # Quiet snapshot during the wait; only print on transitions to avoid
    # log spam. We re-render the full table on the final tick (success or
    # timeout) so the operator sees the per-component verdict.
    if _boot_ready_snapshot 1; then
      _boot_ready_snapshot 0 || true   # print final all-green table
      ok "boot-ready: all green after ${elapsed}s"
      return 0
    fi
    sleep "$interval"
    elapsed=$((elapsed + interval))
  done

  err "boot-ready: timeout after ${timeout}s — current state:"
  _boot_ready_snapshot 0 || true
  return 2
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
    codex-agent|codex_agent) bash "$LIB_DIR/codex_agent.sh" logs "$tail_n" ;;
    log-monitor|log_monitor|stack-logs|stack_logs) tail -n "$tail_n" "$(_log_monitor_logfile)" 2>/dev/null || warn "no log yet" ;;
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

  up      [--no-ros] [--no-foxglove] [--no-agents] [--wait-ready] [<component>]  bring stack up
  down    [<component>]                           stop one or all
  status                                          per-component table
  restart <component>                             stop+start one
  logs    <component> [--tail N]                  view logs
  agents  <list|start|stop|status>                wrap individual agents
  boot-ready [--timeout N] [--with-motion]        block until all CONTINUOUS up

Components: redis, obs_bridge, foxglove, codex-agent, llm-shim, continuous, agents
            (or any continuous service / innate-os agent name).
EOF
}

main() {
  local cmd="${1:-}"; shift || true
  case "$cmd" in
    up)         cmd_up         "$@" ;;
    down)       cmd_down       "$@" ;;
    status)     cmd_status     "$@" ;;
    restart)    cmd_restart    "$@" ;;
    logs)       cmd_logs       "$@" ;;
    agents)     cmd_agents     "$@" ;;
    boot-ready|boot_ready) cmd_boot_ready "$@" ;;
    -h|--help|help|"") usage ;;
    *) err "unknown subcommand: $cmd"; usage; return 2 ;;
  esac
}

main "$@"
