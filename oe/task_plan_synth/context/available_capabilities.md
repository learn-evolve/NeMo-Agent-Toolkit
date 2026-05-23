# Available capabilities

## skill: _skill_eval
- path: `/home/jetson1/skills/_skill_eval`
- entrypoint: `/home/jetson1/skills/_skill_eval/skill.py`

---
name: _skill_eval
description: Base evaluator inherited by every skill. Given a target skill name and a list of scenarios, exercises the skill against the live bus, captures bus traffic + camera frames + evt.log entries + on-disk artifacts, scores against an expectations file, and emits a per-run report.md + summary.json under runs/_skill_eval/<target>/<ts>/. On completion, appends one record to ~/skills/<target>/lessons.jsonl so the mid-corrector and high-skill-author have a fresh per-skill memory entry. Standalone — no robot required; cleanly reports "infrastructure prerequisite missing" when Redis is down.
metadata:
  type: meta_skill
  tier: low
  invokes: redis (psubscribe '*' + publish), filesystem (/dev/shm cameras, ~/skills/<target>/evt.log), subprocess (the target skill), harness.lessons.append
---

# _skill_eval — the base per-skill evaluator

## skill: arg_probe
- path: `/home/jetson1/skills/arg_probe`
- entrypoint: `/home/jetson1/skills/arg_probe/skill.py`

---
name: arg_probe
description: Minimal test skill that prints the provided target argument to stdout and exits 0.
metadata:
  type: harness_skill
  tier: low
  invokes: subprocess
---

# arg_probe

## skill: arm_goto_preset
- path: `/home/jetson1/skills/arm_goto_preset`
- entrypoint: `/home/jetson1/skills/arm_goto_preset/skill.py`

---
name: arm_goto_preset
description: Bias the arm_controller's MPPI explorer toward a named joint-space preset for a TTL window. The explorer keeps generating per-rollout Gaussian-noise variants AROUND the preset (it does NOT snap to it), so motion stays smooth and the planner can still deviate when score wins. Use to focus arm exploration on a known healthy posture (e.g. `carry_tucked`, `grasp_approach_C`, `floor_sweep_far`) during a BT step.
metadata:
  type: harness_skill
  tier: low
  invokes: redis ctl.arm.focus_preset
---

# arm_goto_preset — bias the trajectory_explorer toward a named preset

## skill: arm_health
- path: `/home/jetson1/skills/arm_health`
- entrypoint: `/home/jetson1/skills/arm_health/skill.py`

---
name: arm_health
description: Gate/recover the Maurice arm before continuous MPPI control. Checks ROS nodes, arm joint-state freshness, torque/reboot services, planner status, and performs an optional tiny motion sanity test.
metadata:
  type: robot_healthcheck
  invokes: ros2 CLI, rclpy, /mars/arm/state, /mars/arm/torque_on, /mars/arm/reboot, /maurice_arm_planner/status
---

# arm_health

## skill: arm_move_to_xyz
- path: `/home/jetson1/skills/arm_move_to_xyz`
- entrypoint: `/home/jetson1/skills/arm_move_to_xyz/skill.py`

---
name: arm_move_to_xyz
description: Self-contained ROS Cartesian arm move skill. Publishes the target on /ik_delta, waits for /ik_solution from kdl_ik_from_file, dispatches the solved joints through /mars/arm/goto_js_v2, and optionally opens the gripper on arrival. Used by subtree pick_all_yellow_to_crate.json.
metadata:
  type: harness_skill
  tier: low
  invokes: rclpy (/ik_delta, /ik_solution, /mars/arm/state, /mars/arm/torque_on, /mars/arm/goto_js_v2, /mars/arm/reboot), redis ctl.arm.contribute
---

# arm_move_to_xyz — Cartesian arm move

## skill: arm_mux
- path: `/home/jetson1/skills/arm_mux`
- entrypoint: `/home/jetson1/skills/arm_mux/skill.py`

---
name: arm_mux
description: MPPI cost-composition registry. Long-running daemon that subscribes ctl.arm.contribute, maintains a TTL-expiring (owner, kind) map of arm-cost contributions, and publishes evt.arm.contributions snapshots + change events for dashboards and the future MPPI consumer. Shadow mode in v1 — pure observer, MPPI still uses its hard-coded cost. See arm_mux/CONTROLLER_INTEGRATION.md for the contract.
invokes: redis (ctl.arm.contribute → evt.arm.contributions, evt.arm.contributions.change, evt.arm.contributions.error, evt.arm.override)
---

# arm_mux — MPPI cost-composition registry (shadow mode)

The actuator-arbitration design in `arm_mux/CONTROLLER_INTEGRATION.md` proposes that
every controller wanting to influence the arm publishes a *contribution* with a TTL,

## skill: arm_safety_baseline
- path: `/home/jetson1/skills/arm_safety_baseline`
- entrypoint: `/home/jetson1/skills/arm_safety_baseline/skill.py`

arm_safety_baseline — universal pose-envelope + idle-bias contributions.

Long-running daemon. Always-on background companion to arm_mux. Sources the
joint invariants documented in
  innate-os/ros2_ws/src/maurice_bot/maurice_arm_planner/maurice_arm_planner/arm_presets.py
and publishes them on `ctl.arm.contribute` as two low-weight contributions:

  1. `joint_soft_limit` — penalize rollouts that drift outside the envelope

## skill: bag-recorder
- path: `/home/jetson1/skills/bag-recorder`
- entrypoint: `/home/jetson1/skills/bag-recorder/skill.py`

---
name: bag-recorder
description: Records a ROS2 bag per trial. Starts `ros2 bag record` on ctl.trial.start into the trial dir's `bag/` subdir; SIGINTs the recorder on ctl.trial.stop, waits for the bag to close cleanly (metadata.yaml written), and writes a `bag.READY` marker so episode-close/janitor know the bag is complete. Default topic list covers joint_states, tf, odom, perception, and downsampled images; override via HARNESS_BAG_TOPICS. Skips cleanly with `bag.skipped reason=no_ros2` when ros2 isn't on PATH.
metadata:
  type: harness_skill
  tier: low
  invokes: ros2 bag (subprocess), redis
---

# bag-recorder — ROS2 bag per trial

## skill: base_explore
- path: `/home/jetson1/skills/base_explore`
- entrypoint: `/home/jetson1/skills/base_explore/skill.py`

---
name: base_explore
description: Long-running rclpy daemon that stays resident but is silent by default. Subscribes /perception/left/detections_3d and Redis ctl.base_explore.set. When leased with {"mode":"search","target":"yellow block","timeout_s":60}, it searches/tracks only matching detections and publishes /cmd_vel only while active. {"mode":"off"} returns it to silent mode. All angular commands are slew-limited to ±0.3 rad/s² for smoothness. Heartbeats every 5s, exits cleanly on SIGTERM/SIGINT.
metadata:
  type: harness_skill
  tier: low
  invokes: rclpy (/perception/left/detections_3d, /cmd_vel)
---

# base_explore — leased perception-driven base nudger

## skill: behavior-tree-runner
- path: `/home/jetson1/skills/behavior-tree-runner`
- entrypoint: `/home/jetson1/skills/behavior-tree-runner/skill.py`

---
name: behavior-tree-runner
description: Tick-based behavior tree engine. Loads a JSON tree (validated against contracts/bt.schema.json), ticks it at fixed rate, and reports SUCCESS / FAILURE / TIMEOUT. Composite nodes (sequence/selector/parallel) and decorators (retry/inverter/timeout) compose leaves that can invoke other skills, publish to the bus, or — in v2 — fire event-driven LLM decisions.
metadata:
  type: harness_skill
  tier: low
  invokes: (optional) other skills via subprocess, redis for bus_emit/llm leaves
---

# behavior-tree-runner — composable behavior trees for skills

## skill: boot_announce
- path: `/home/jetson1/skills/boot_announce`
- entrypoint: `/home/jetson1/skills/boot_announce/skill.py`

---
name: boot_announce
description: One-shot boot announcement skill. Speaks the verbal --help banner (available voice commands like "pause", "stop", "resume", "replan", "find a yellow block", etc.) verbatim on /brain/tts. Exits SUCCESS once the banner is spoken (or after a 5s timeout if the TTS publisher never gains a subscriber). Wired as the first leaf in root.json. Idle is now the natural default — task_filter_node and task_supervisor both default to awaiting input, so this skill no longer needs to seed a synthetic ctl.task.set.
metadata:
  type: harness_skill
  tier: low
  invokes: rclpy (/brain/tts)
---

# boot_announce — verbal --help banner on boot

## skill: bt-author
- path: `/home/jetson1/skills/bt-author`
- entrypoint: `/home/jetson1/skills/bt-author/skill.py`

---
name: bt-author
description: Meta-refine loop for behavior trees. Subscribes to ctl.bt-author.request, receives a tree + a refinement goal (e.g. postmortem proposal), produces a proposed RFC-6902 JSON Patch against the tree. v1 is a stub responder that emits a deterministic no-op patch so the request-reply loop and behavior-tree-runner's apply-patch path can be exercised end-to-end without model calls. v2 wires VLM/LLM through the local shim.
metadata:
  type: harness_skill
  tier: low
  invokes: redis, jsonschema
---

# bt-author — behavior-tree refinement loop

## skill: bt_refine_bridge
- path: `/home/jetson1/skills/bt_refine_bridge`
- entrypoint: `/home/jetson1/skills/bt_refine_bridge/skill.py`

---
name: bt_refine_bridge
description: Close the test → trial → postmortem → refine loop. Subscribes to evt.postmortem.complete; when a trial finishes with a non-empty proposal.diff in its trial dir, reads the currently-active BT tree, publishes ctl.bt-author.request with the proposal goal, waits for ctl.bt-author.reply, validates the patch, and saves the patched tree under trees/proposed/<tree>.next.json. Never auto-promotes to root.json — that remains a human decision. Idempotent: re-running on the same trial is a no-op once .refine_bridged exists in the trial dir.
metadata:
  type: harness_skill
  tier: low
  invokes: redis (evt.postmortem.complete, ctl.bt-author.{request,reply}, evt.log), subprocess (harness bt validate)
---

# bt_refine_bridge — auto-bridge postmortem → bt-author

## skill: come_here
- path: `/home/jetson1/skills/come_here`
- entrypoint: `/home/jetson1/skills/come_here/skill.py`

---
name: come_here
description: Operator-summon skill. Triggered by ctl.voice.command action=come_here. Leases base_explore with target=person to drive toward the operator, requests a head tilt on /mars/head/set_position, and speaks a varied greeting on arrival ("yes?", "what's up?", "I'm here, what do you need?"). If no person detection is fresh for >5s, falls back to "Which way should I turn? I can't see you." and pivots in place every 8s asking for verbal direction. Exits SUCCESS once the operator issues their next ctl.voice.task or ctl.voice.command.
metadata:
  type: harness_skill
  tier: low
  invokes: redis (ctl.base_explore.set, ctl.voice.feedback), rclpy (/mars/head/set_position, /brain/tts)
---

# come_here — operator summon

## skill: data-harvester
- path: `/home/jetson1/skills/data-harvester`
- entrypoint: `/home/jetson1/skills/data-harvester/skill.py`

---
name: data-harvester
description: Walks finalized trial dirs (those with .hf_verified) and extracts training samples — YOLO crops at every obs.vision detection timestamp, grasp samples on successful pick trials. Two modes: `local` scans ~/.learning-harness/runs/; `hf` pulls trial bundles from peer bots' HuggingFace dataset repos. Idempotent via per-trial .harvested marker and a state file. Designed to fire from a BT subtree on a periodic gate (default 15 min) ahead of the janitor's prune phase so images are still on disk.
metadata:
  type: harness_skill
  tier: low
  invokes: rosbag2_py (optional), huggingface_hub (optional), opencv (cv2)
---

# data-harvester — extract training samples from trial dirs

## skill: episode-close
- path: `/home/jetson1/skills/episode-close`
- entrypoint: `/home/jetson1/skills/episode-close/skill.py`

---
name: episode-close
description: On ctl.trial.stop, finalize the trial directory and push it to HuggingFace as a dataset commit. Async (thread pool) — never blocks the bus. HF push is on by default; opt out by setting HARNESS_HF_OFF=1. Waits up to HARNESS_POSTMORTEM_WAIT_S (default 60s) for high-postmortem artifacts (summary.md, proposal.md, proposal.diff) before pushing so the dataset commit includes them; if the wait times out, emits episode.push.skipped reason=postmortem_timeout and leaves the trial dir intact for a later backfill push.
metadata:
  type: harness_skill
  tier: low
  invokes: huggingface_hub
---

# episode-close — HF push on trial stop

## skill: find_target
- path: `/home/jetson1/skills/find_target`
- entrypoint: `/home/jetson1/skills/find_target/skill.py`

---
name: find_target
description: Search policy that finds a named target (e.g. "yellow block", "person") by escalating through four phases — sit-and-watch the current view, sweep arm postures via arm_goto_preset, spin the base via base_explore, then a VLM fallback via inspect_scene. Exits SUCCESS with the target's xyz when found, FAILURE on timeout. Composes existing primitives — does not move the wheels or the arm directly; it leases base_explore and biases the arm explorer instead.
metadata:
  type: harness_skill
  tier: low
  invokes: rclpy (/perception/left/detections_3d), redis (ctl.arm.focus_preset, ctl.base_explore.set, ctl.search.*), subprocess (inspect_scene)
---

# find_target — escalating search policy for a named target

## skill: follow_me
- path: `/home/jetson1/skills/follow_me`
- entrypoint: `/home/jetson1/skills/follow_me/skill.py`

---
name: follow_me
description: Track-and-follow skill. Triggered by ctl.voice.command action=follow_me. Leases base_explore with target=person and a follow-distance band (0.8m-1.2m). When the operator walks, base creeps to maintain the band; when they stop, base goes idle but stays alert. Narrates surroundings every ~15s via evt.log (narrator turns it into casual J-3SO commentary). Exits SUCCESS when the operator says "hey bot stop" / "stop" / "stay" / new ctl.voice.task, or after FOLLOW_ME_MAX_S hard cap.
metadata:
  type: harness_skill
  tier: low
  invokes: redis (ctl.base_explore.set, evt.log), rclpy (read-only — uses base_explore for motion)
---

# follow_me — track and follow the operator

## skill: goal_router
- path: `/home/jetson1/skills/goal_router`
- entrypoint: `/home/jetson1/skills/goal_router/skill.py`

---
name: goal_router
description: Compatibility-only Redis-to-ROS bridge kept for old manual scripts. The supported harness/robot boundary is the innate-os ROS package brain_harness_bridge, launched by `harness up --with-motion`; it owns ctl.goal.override -> /arm_goal, ctl.task.set -> /task/prompt, /crate_pose, and /arm_goal_override_active.
metadata:
  type: harness_skill
  tier: low
  invokes: redis, rclpy (/arm_goal)
---

# goal_router — legacy Redis → ROS bridge

## skill: inspect_scene
- path: `/home/jetson1/skills/inspect_scene`
- entrypoint: `/home/jetson1/skills/inspect_scene/skill.py`

---
name: inspect_scene
description: Independent scene critic for robot task success. Collects ROS/cloud observations, YOLO26 detections, arm/planner state, and asks the brain node for an evidence-based verdict instead of trusting planner narration.
metadata:
  type: robot_inspector
  invokes: redis obs_bridge cache, rclpy /mars/arm/state, remote VLM, YOLO26 observation channels
---

# inspect_scene

## skill: launch_arm_stack
- path: `/home/jetson1/skills/launch_arm_stack`
- entrypoint: `/home/jetson1/skills/launch_arm_stack/skill.py`

---
name: launch_arm_stack
description: Preflight that guarantees the harness-owned maurice_bringup arm stack is running. Checks ros2 node list for arm_controller/sampling_controller, arm_command_mux, seg_localize_track_node, and manipulation_server. If any slot is missing, starts one maurice_bringup.launch.py with with_behavior_server:=true and with_cloud:=false, tees stdout/stderr to ~/.learning-harness/runs/_logs/launch_arm_stack/maurice_bringup.log, and polls until all slots appear or STARTUP_TIMEOUT_S elapses.
metadata:
  type: harness_skill
  tier: low
  invokes: ros2 CLI (subprocess)
---

# launch_arm_stack — unified ROS preflight for pick_block / arm_move_to_xyz

## skill: log-stream
- path: `/home/jetson1/skills/log-stream`
- entrypoint: `/home/jetson1/skills/log-stream/skill.py`

---
name: log-stream
description: The only on-disk logger in the harness. Subscribes to obs.*, act.*, evt.*, ctl.trial.*, ctl.plan.* on the Redis bus and writes the canonical 9-file trial directory (episode.h5 + 8 JSONL sidecars). Opens a trial dir on ctl.trial.start; finalizes on ctl.trial.stop. No skill or agent other than log-stream is allowed to touch the trial directory.
metadata:
  type: harness_skill
  tier: low
  invokes: redis, h5py
---

# log-stream — the only logger

## skill: look_around_inspector
- path: `/home/jetson1/skills/look_around_inspector`
- entrypoint: `/home/jetson1/skills/look_around_inspector/skill.py`

---
name: look_around_inspector
description: Bus-driven bridge between the arm controller's LOOK_AROUND state and the inspect_scene VLM skill. Subscribes to ctl.look_around.inspect, fires inspect_scene with the carried target, captures its rich dictation-style output (description, layout, per-detection tracking hints), pipes the description through narrator (/brain/tts), and lets inspect_scene's own publish hook deliver the chosen detection's xyz on ctl.look_around.target. Idempotent: a re-entrant inspect during a still-running call is debounced (60 s default) so the controller can re-emit safely without spawning duplicate VLM round-trips.
metadata:
  type: harness_skill
  tier: mid
  invokes: redis (ctl.look_around.*, evt.scene.*), subprocess (~/skills/inspect_scene/skill.py)
---

# look_around_inspector — VLM-in-the-loop scene critic

## skill: low-executor
- path: `/home/jetson1/skills/low-executor`
- entrypoint: `/home/jetson1/skills/low-executor/skill.py`

---
name: low-executor
description: Validates ctl.plan.amend proposals against the PlanAmend JSONSchema in contracts/events.yaml and publishes ctl.plan.applied (accepted) or ctl.plan.rejected (rejected). Pure validation — no semantic decisions. Also forwards act.cmd to ROS topics when a ROS bridge is configured (today: stubbed, see Phase B).
metadata:
  type: harness_skill
  tier: low
  invokes: redis
---

# low-executor — schema-validated amend acceptor

## skill: low-ingest
- path: `/home/jetson1/skills/low-ingest`
- entrypoint: `/home/jetson1/skills/low-ingest/skill.py`

---
name: low-ingest
description: The 3-tier orchestrator. psubscribe("*") on Redis, classify each message against contracts/routes.yaml, fan it out to the matching skills/agents. Maintains streak counters (failure / plan-rejected) and fires HIGH-tier triggers on threshold. Spawns HIGH agents as subprocesses; runs LOW skills in-thread. The only "decision logic" here is data-driven from routes.yaml.
metadata:
  type: harness_skill
  tier: low
  invokes: redis
---

# low-ingest — the orchestrator

## skill: narrator
- path: `/home/jetson1/skills/narrator`
- entrypoint: `/home/jetson1/skills/narrator/skill.py`

# narrator — continual narrator on /brain/tts + /brain/narration

Long-running. Translates a curated set of redis bus channels into:

1. Short **spoken** lines on the ROS `/brain/tts` topic (audio), and
2. Per-emit **JSON-encoded `std_msgs/String`** records on
   `/brain/narration` (text record bound to ROS time, captured by
   `bag-recorder` for every trial).

The narration topic stays on even in QUIET mode — only the TTS audio is

## skill: observe
- path: `/home/jetson1/skills/observe`
- entrypoint: `/home/jetson1/skills/observe/skill.py`

---
name: observe
description: One-shot read of the latest obs_bridge state from the Redis bus (proprio + cameras + obs.ready) without resetting or modifying anything. Lighter-weight than reset; use when you only need a current sensor frame for a plan step.
metadata:
  type: harness_skill
  invokes: redis, obs_bridge
---

# observe — point-in-time sensor read

## skill: online-planner
- path: `/home/jetson1/skills/online-planner`
- entrypoint: `/home/jetson1/skills/online-planner/skill.py`

---
name: online-planner
description: Online point-to-point planner — given the current pose and a goal, computes one step toward the goal and publishes a single Action (or a chunk) on the obs_bridge `act.cmd` channel. Replans every tick from fresh observations instead of committing to a precomputed trajectory.
metadata:
  type: harness_skill
  invokes: redis, obs_bridge, innate-uninavid (optional)
---

# online-planner — point-to-point, replan every tick

## skill: pick_block
- path: `/home/jetson1/skills/pick_block`
- entrypoint: `/home/jetson1/skills/pick_block/skill.py`

---
name: pick_block
description: One-shot block pick/place primitive. Default backend uses Innate ManipulationInterface smooth arm services; legacy planner mode is explicit.
metadata:
  type: robot_primitive
  invokes: rclpy, /perception/left/detections_3d, tf2, /mars/arm/state, /mars/arm/goto_js_v2, /mars/arm/goto_js_trajectory
---

# pick_block — color-flagged closed-loop pick

## skill: plan_synth
- path: `/home/jetson1/skills/plan_synth`
- entrypoint: `/home/jetson1/skills/plan_synth/skill.py`

---
name: plan_synth
description: OE seed-2 wrapper. Reads the refined prompt published by prompt_refine on ctl.task.refined, collects a short window of explore telemetry from the bus (obs.proprio + obs.vision.*), drops both into the task_plan_synth OE project's context/ dir, runs `harness oe run task_plan_synth` for a few iterations, then publishes the synthesized plan on ctl.task.plan (and a normalized ctl.task.set so the continuous planner picks it up). Used as the second skill leaf in per_attempt_v2.json.
metadata:
  type: harness_skill
  tier: low
  invokes: redis (subscribe ctl.task.refined + obs.*, publish ctl.task.plan + ctl.task.set), harness oe run, llm-shim
---

# plan_synth — explore-telemetry-aware planner

## skill: preset_executor
- path: `/home/jetson1/skills/preset_executor`
- entrypoint: `/home/jetson1/skills/preset_executor/skill.py`

---
name: preset_executor
description: Long-running rclpy daemon that turns named joint-space presets into a stream of skills-owned Cartesian goals on `/arm_goal`. Subscribes to `ctl.arm.focus_preset` on Redis; when a focus is set, runs KDL FK on each of the preset's keypoints and walks through them sequentially — advancing when the EE is within `pos_tol` of the current keypoint or after a per-keypoint dwell elapses, whichever comes first. Loops the keypoint set for the TTL window. Backend-agnostic — works with `arm_controller`, `sampling_controller`, or any node that consumes `/arm_goal`. Heartbeats every 5s, SIGTERM-clean.
metadata:
  type: harness_skill
  tier: low
  invokes: rclpy (/mars/arm/state, /arm_goal), redis ctl.arm.focus_preset, KDL FK
---

# preset_executor — keypoint walker for joint-space presets

## skill: print_target
- path: `/home/jetson1/skills/print_target`
- entrypoint: `/home/jetson1/skills/print_target/skill.py`

---
name: print_target
description: Minimal test skill that prints the provided target argument to stdout and exits 0.
metadata:
  type: harness_skill
  tier: low
  invokes: subprocess
---

# print_target

## skill: prompt_refine
- path: `/home/jetson1/skills/prompt_refine`
- entrypoint: `/home/jetson1/skills/prompt_refine/skill.py`

---
name: prompt_refine
description: Refines a raw verbal task prompt into a structured BT-planner plan by cloning the task_prompt_refine OE project for one invocation, running `harness oe run` for 2 iterations (LLM shim), and publishing the best_program.md as ctl.task.refined on Redis. Returns the refined goal line on stdout. Implements the "Prompt refinement via oe-skills" convention.
metadata:
  type: harness_skill
  tier: low
  invokes: redis (ctl.task.refined publish), harness oe run, llm-shim
---

# prompt_refine — verbal prompt to structured plan

## skill: reset
- path: `/home/jetson1/skills/reset`
- entrypoint: `/home/jetson1/skills/reset/skill.py`

---
name: reset
description: Reset the bot via obs_bridge (publish ctl.reset.request, wait for obs.ready) and capture a single grounding snapshot — robot proprio, both cameras, obs_bridge channel health, stack status — to hand off to the next agent. Use when starting a new agent, recovering from an interrupt, or before issuing the first act.cmd.
metadata:
  type: harness_skill
  invokes: redis, obs_bridge
---

# reset — request reset, await ready, snapshot environment

## skill: scene_critic
- path: `/home/jetson1/skills/scene_critic`
- entrypoint: `/home/jetson1/skills/scene_critic/skill.py`

---
name: scene_critic
description: Clinical 5 Hz VLM scene critic for the wrist camera. Subscribes to the raw wrist frame (`/mars/arm/image_raw`), the YOLO-annotated debug frame (`/perception/wrist/debug/image_annotated/compressed`), and the live `/perception/wrist/detections` array. On each tick it snapshots the most recent (raw, annotated, detections) triple, base64-encodes both images, and POSTs them to the local llm-shim (`http://127.0.0.1:11435`) with a strict-JSON system prompt. The VLM returns a structured workspace description — enumerated objects with color/shape/grid-position from a fixed enum, groupings, gripper visibility, and per-detection YOLO corrections. Output is republished on Redis as `evt.scene.wrist.detailed` (full envelope) and `evt.scene.wrist.corrections` (just the label-correction list). Bypasses the chatty `brain` node entirely — direct shim call, JSON-only response. Backpressure-safe: never more than one outstanding VLM call (`evt.scene.wrist.skipped reason=in_flight`). Stale images (>1 s) yield `evt.scene.wrist.stale`.
metadata:
  type: perception_critic
  invokes: rclpy /mars/arm/image_raw + /perception/wrist/debug/image_annotated[/compressed] + /perception/wrist/detections, local llm-shim VLM, redis pub
---

# scene_critic

## skill: stuck_recovery
- path: `/home/jetson1/skills/stuck_recovery`
- entrypoint: `/home/jetson1/skills/stuck_recovery/skill.py`

---
name: stuck_recovery
description: Generic "if motion stalled, back up + reassess + retry" loop. Wraps any motion-attempt callable with caller-supplied validation, narrates honestly, escalates speed/duration each retry, and returns a structured result. Orchestrator-agnostic — composes callables only.
metadata:
  type: harness_skill
  invokes: caller-supplied callables (no new ROS topics or services)
---

# stuck_recovery — validated motion loop with backup + retry

## skill: sysmon
- path: `/home/jetson1/skills/sysmon`
- entrypoint: `/home/jetson1/skills/sysmon/skill.py`

# sysmon — continuous all-systems-online watchdog

Loops at CHECK_PERIOD_S (default 15s) and:

1. Discovers every harness-managed continuous service via
   `~/.learning-harness/state/agents/continuous/*.pid`.
2. For each, checks the pidfile's PID is alive (`kill -0`).
3. If dead, runs `harness up <name>` to relaunch. Throttles re-attempt to
   one per RESTART_COOLDOWN_S (default 60s) per service.
4. On every cycle, publishes `evt.log` `health.tick` with up/down counts

## skill: systems_check
- path: `/home/jetson1/skills/systems_check`
- entrypoint: `/home/jetson1/skills/systems_check/skill.py`

---
name: systems_check
description: Self-diagnose skill triggered by "hey bot systems check" (ctl.voice.command action=systems_check). Runs a parallel sweep across redis, harness continuous services, ROS node liveness, camera feed freshness, arm joint-state freshness, lidar freshness, perception detection freshness, and obs_bridge channel health, then speaks a concise one-paragraph status verdict in J-3SO voice via evt.log (narrator picks it up). Each subsystem check uses inspect_scene's evidence-based pattern: it doesn't trust pidfiles, it samples the actual data stream. Exits SUCCESS regardless of findings — the verdict is the output. The narrator will report any failures honestly.
metadata:
  type: harness_skill
  tier: low
  invokes: redis (channels.* sampling), filesystem (pidfiles), ros2 node list, llm-shim (optional)
---

# systems_check — "hey bot, are you ok?"

## skill: task_supervisor
- path: `/home/jetson1/skills/task_supervisor`
- entrypoint: `/home/jetson1/skills/task_supervisor/skill.py`

---
name: task_supervisor
description: Long-running task state machine. Subscribes /mars/arm/state and /perception/left/detections_3d; publishes evt.task.progress snapshots and ctl.goal.override refocus nudges. Cycles a focus color through yellow→red→blue→green; on attempt timeout it emits evt.attempt.failure (telemetry), not ctl.task.complete. Heartbeats every 5s, exits cleanly on SIGTERM.
metadata:
  type: harness_skill
  tier: low
  invokes: redis, rclpy (/mars/arm/state, /perception/left/detections_3d)
---

# task_supervisor — color-cycling task state machine

## skill: vlm-labeler
- path: `/home/jetson1/skills/vlm-labeler`
- entrypoint: `/home/jetson1/skills/vlm-labeler/skill.py`

---
name: vlm-labeler
description: Drains datasets/yolo-queue/ by sending each cropped detection to the configured vision-capable model through the local Anthropic-compatible shim. Returns a 3-7 word class label plus a normalized canonical class id; promotes labeled samples into datasets/yolo-<color>/{images,labels}/train/ in standard YOLO format. Updates data.yaml with the running class taxonomy. Idempotent — re-running skips already-labeled crops.
metadata:
  type: harness_skill
  tier: low
  invokes: anthropic SDK client via local shim, huggingface_hub (optional, for push)
---

# vlm-labeler — local-shim vision pass over the YOLO queue

## skill: vlm_depth_guide
- path: `/home/jetson1/skills/vlm_depth_guide`
- entrypoint: `/home/jetson1/skills/vlm_depth_guide/skill.py`

---
name: vlm_depth_guide
description: Long-running rclpy + redis service that detects 'stuck' arm states (same closest detection has been closest >5s AND end-effector displacement <1cm over the last 3s) and uses a vision-language model (${HARNESS_REASONING_MODEL} via the local llm-shim at http://127.0.0.1:11435/v1/chat/completions) to propose a small Cartesian correction {dx, dy, dz} in meters, capped at 5cm magnitude. Default-off — gated by a Redis lease on ctl.vlm_depth_guide.set. Only while leased {"mode":"watch"} does it run the stuck detector and publish ctl.goal.override (with meta.source=vlm_depth_guide). The lease auto-expires after timeout_s; subscriptions stay up while idle so caches warm. Heartbeats every 5s, SIGTERM-clean.
metadata:
  type: harness_skill
  tier: low
  invokes: rclpy (/mars/arm/state, /perception/left/detections_3d, /mars/main_camera/left/image_rect_color), redis (ctl.vlm_depth_guide.set, ctl.goal.override, obs.proprio, evt.log), http (llm-shim @ 127.0.0.1:11435)
---

# vlm_depth_guide — VLM-driven nudge when the arm is stuck

## skill: vlm_detection_critic
- path: `/home/jetson1/skills/vlm_detection_critic`
- entrypoint: `/home/jetson1/skills/vlm_detection_critic/skill.py`

---
name: vlm_detection_critic
description: Continuous VLM validation of YOLO detections across the robot's two perception streams — `eyes` (the head stereo pair, 3D-fused upstream; the VLM sees BOTH left and right eye images for parallax/occlusion checks) and `wrist` (monocular close-up). Republishes corrected `_vlm` mirror topics at 5 Hz with last-known per-track-id corrections (TTL-gated); a saturated background worker keeps the correction table fresh against the local llm-shim. Advisory in spirit — consumers opt in by switching to the `_vlm` topics.
metadata:
  type: perception_critic
  invokes: rclpy /perception/{left,wrist}, /mars/main_camera/{left,right}, /mars/arm/image_raw, local llm-shim VLM
---

# vlm_detection_critic

## skill: voice_router
- path: `/home/jetson1/skills/voice_router`
- entrypoint: `/home/jetson1/skills/voice_router/skill.py`

---
name: voice_router
description: STT → Redis bridge — the actual mic loop. Subscribes to the ROS topic /brain/chat_in (populated by MicroInput via OpenAI Realtime API), debounces on the wake word "hey bot" / "ok bot" / "maurice", maps the trailing words to a fixed verb vocabulary (pause/stop/resume/stop_and_replan/replan/status/systems_check/come_here/follow_me/watch_me/demo_done), and publishes ctl.voice.command (verb) or ctl.voice.task (free-form) on Redis. Without this skill, brain_client speaks but never hears — verb actions only fire via manual redis-cli PUBLISH. With it, the operator's voice closes the per_attempt loop end-to-end.
metadata:
  type: harness_skill
  tier: low
  invokes: rclpy (/brain/chat_in), redis (ctl.voice.*)
---

# voice_router — make the bot listen

## skill: watch_human_demo
- path: `/home/jetson1/skills/watch_human_demo`
- entrypoint: `/home/jetson1/skills/watch_human_demo/skill.py`

---
name: watch_human_demo
description: Imitation-learning entry point. Operator says "hey bot watch me", demonstrates a task in the environment, says "hey bot I'm done". watch_human_demo records every perception stream during the demo window (cam frames, YOLO/VLM detections per camera, lidar scans, operator voice narration, proprio), sends the bundle to the local llm-shim VLM for a structured task description, dynamically scaffolds an OpenEvolve project under oe/demo_<id>/, runs N OE iterations to refine the plan, then publishes the resolved plan as ctl.voice.task so the per_attempt loop executes it. While executing, subscribes to ctl.demo.feedback for operator over-talk and queues each interjection as additional context for the next OE iteration. Narrates every phase transition via evt.demo.phase (narrator turns those into J-3SO commentary).
metadata:
  type: harness_skill
  tier: low
  invokes: redis (multi-channel sub/pub), filesystem (runs/demos/<id>/), llm-shim (http://127.0.0.1:11435), harness oe run
---

# watch_human_demo — learn from a human demonstration

## agent: high-planner
- path: `/home/jetson1/agents/high-planner`
- entrypoint: `/home/jetson1/agents/high-planner/agent.py`

---
name: high-planner
description: Local-shim long-horizon planner. Subscribes to ctl.agent.high-planner.invoke; on each invocation streams a sequence of TrialSpecs via the emit_trial tool, persists them to runs/plans/<exp>.json, and publishes each one as ctl.plan.current. Triggered by experiment start (no plan file), 3 consecutive ctl.plan.rejected events, or manual harness learn replan.
metadata:
  type: harness_agent
  tier: high
  invokes: redis, anthropic SDK client via local shim
---

# high-planner — local-shim long-horizon planner

## agent: high-postmortem
- path: `/home/jetson1/agents/high-postmortem`
- entrypoint: `/home/jetson1/agents/high-postmortem/agent.py`

---
name: high-postmortem
description: Local-shim LLM post-mortem analyst. On every ctl.trial.stop, reads the trial directory (trial.json + sidecars), streams a model call with three tools (summarize, propose, diff), and writes summary.md / proposal.md / proposal.diff into the trial dir so episode-close can include them in the HF push.
metadata:
  type: harness_agent
  tier: high
  invokes: redis, anthropic SDK client via local shim
---

# high-postmortem — local-shim success/fail analyst

## agent: high-skill-author
- path: `/home/jetson1/agents/high-skill-author`
- entrypoint: `/home/jetson1/agents/high-skill-author/agent.py`

---
name: high-skill-author
description: Local-shim skill-author. Triggered when evt.attempt.failure fires 5× in a row on the same skill (or by ad-hoc invokes). Reads the failing skill dir + recent trial logs, parses the full inventory of available skills+agents, and produces EITHER a proposed BT subtree composing existing skills OR a brand-new skill file. Phase B live — real model calls + file writes.
metadata:
  type: harness_agent
  tier: high
  invokes: redis, local llm-shim
---

# high-skill-author — Phase B live

## agent: mid-corrector
- path: `/home/jetson1/agents/mid-corrector`
- entrypoint: `/home/jetson1/agents/mid-corrector/agent.py`

---
name: mid-corrector
description: Local-shim configured model loop that watches obs.proprio, ctl.trial.result, and the rolling evt.log buffer; at ~2 Hz proposes a PlanAmend on ctl.plan.amend when adjustments are warranted. Forces tool use for structured output (propose_amend or skip_tick); streams reasoning chunks to evt.annotate. Worker thread per tick; in-flight calls cancel when newer ticks land. Never blocks the LOW tier. Gated by trial-active state — buffer keeps filling regardless, but the model call only fires between ctl.trial.start and ctl.trial.stop / ctl.trial.result so it doesn't emit amend proposals when no trial is running.
metadata:
  type: harness_agent
  tier: mid
  invokes: redis, anthropic SDK client via local shim
---

# mid-corrector — local-shim correction loop

## agent: mid-skill-tester
- path: `/home/jetson1/agents/mid-skill-tester`
- entrypoint: `/home/jetson1/agents/mid-skill-tester/agent.py`

---
name: mid-skill-tester
description: Mid-tier trial executor. Reads a PlanResponse or legacy TrialSpec array, publishes ctl.trial.start / ctl.trial.go / ctl.trial.stop per trial, runs each skill_chain step as a local skill subprocess, and publishes ctl.trial.result with per-step stats. Serve mode observes trial results for later amendment policy.
metadata:
  type: harness_agent
  tier: mid
  invokes: redis
---

# mid-skill-tester — trial executor

## innate-skill: arm_circle_motion
- path: `/home/jetson1/innate-os/skills/arm_circle_motion.py`
- entrypoint: `/home/jetson1/innate-os/skills/arm_circle_motion.py`

Arm Circle Motion Skill - Move arm in a circular pattern.

## innate-skill: arm_move_to_xyz
- path: `/home/jetson1/innate-os/skills/arm_move_to_xyz.py`
- entrypoint: `/home/jetson1/innate-os/skills/arm_move_to_xyz.py`

Arm Move To XYZ Skill - Move arm to a Cartesian position using IK.

## innate-skill: arm_utils
- path: `/home/jetson1/innate-os/skills/arm_utils.py`
- entrypoint: `/home/jetson1/innate-os/skills/arm_utils.py`

Arm Utils Skill - Torque on, torque off, or reboot the arm servos.

## innate-skill: arm_zero_position
- path: `/home/jetson1/innate-os/skills/arm_zero_position.py`
- entrypoint: `/home/jetson1/innate-os/skills/arm_zero_position.py`

Arm Zero Position Skill - Move arm to all-zeros joint position.

## innate-skill: audio_listener
- path: `/home/jetson1/innate-os/skills/audio_listener.py`
- entrypoint: `/home/jetson1/innate-os/skills/audio_listener.py`

audio_listener — capture a short audio window and report tonal content.

Used to confirm a xylophone strike actually produced a note (and roughly
which one). Uses sounddevice on the Arducam USB mic (card 0 / hw:0,0).

Public API:

    L = AudioListener(samplerate=16000, device=0, channels=1)

## innate-skill: detect_opponent_move
- path: `/home/jetson1/innate-os/skills/detect_opponent_move.py`
- entrypoint: `/home/jetson1/innate-os/skills/detect_opponent_move.py`

Skill that detects the opponent's last chess move by comparing the known
board state (FEN) against what the cameras currently see.

Uses two images (main camera wide view + wrist camera overhead close-up)
and asks Gemini to identify which legal move was played.  The board state
is persisted in ~/chess_game_state.json.

## innate-skill: head_emotion
- path: `/home/jetson1/innate-os/skills/head_emotion.py`
- entrypoint: `/home/jetson1/innate-os/skills/head_emotion.py`

Head Emotion Skill - Express emotions through vertical head (tilt) movements.

## innate-skill: human_supervisor
- path: `/home/jetson1/innate-os/skills/human_supervisor.py`
- entrypoint: `/home/jetson1/innate-os/skills/human_supervisor.py`

human_supervisor — listen to the user's voice in parallel with another skill.

The user said: "I want a skill that runs in parallel with the xylophone and
listens to me — like 'did I hit it?' 'left a bit' 'no try again' — and
makes slight adjustments."

This sub-skill:
  1. Activates the brain's input_manager mic device (OpenAI Realtime →

## innate-skill: look_around
- path: `/home/jetson1/innate-os/skills/look_around.py`
- entrypoint: `/home/jetson1/innate-os/skills/look_around.py`

look_around — default exploration sub-skill used when "we can't see anything".

Three modes. Each yields the detector's result (truthy = found, falsy = keep
looking) and stops early on the first find.

    look_around_base(orch, narration, detect)        # spin in place
    look_around_arm(orch, narration, detect)         # sweep wrist-camera
    look_around_both(orch, narration, detect)        # arm sweep at each pose

## innate-skill: narration
- path: `/home/jetson1/innate-os/skills/narration.py`
- entrypoint: `/home/jetson1/innate-os/skills/narration.py`

Narration — streams what a skill / orchestrator is actually doing so that
what Maurice SAYS reflects what HAPPENED, not what was intended.

Three sinks per event:

1. JSON event on /skill_narration (any agent / dashboard / logger subscribes)
2. Append to a failure log file (jsonl) when kind=="fail" (postmortems)
3. Spoken line on /brain/tts — derived from VALIDATION METRICS, not intent

## innate-skill: navigate_to_position
- path: `/home/jetson1/innate-os/skills/navigate_to_position.py`
- entrypoint: `/home/jetson1/innate-os/skills/navigate_to_position.py`

(no summary found)

## innate-skill: navigate_to_position_sim
- path: `/home/jetson1/innate-os/skills/navigate_to_position_sim.py`
- entrypoint: `/home/jetson1/innate-os/skills/navigate_to_position_sim.py`

(no summary found)

## innate-skill: navigate_with_vision
- path: `/home/jetson1/innate-os/skills/navigate_with_vision.py`
- entrypoint: `/home/jetson1/innate-os/skills/navigate_with_vision.py`

Navigate With Vision Skill — sends a natural-language navigation instruction
to the UniNavid cloud service and follows the returned action commands until
the goal is reached (or canceled).

Uses the ``navigate_instruction`` ROS 2 action server exposed by the
``innate_uninavid`` node.

## innate-skill: pick_up_piece_simple
- path: `/home/jetson1/innate-os/skills/pick_up_piece_simple.py`
- entrypoint: `/home/jetson1/innate-os/skills/pick_up_piece_simple.py`

Pick Up Piece Simple Skill - Pick up and place chess pieces using only
calibration data and arm orientation, without Gemini vision or base driving.

Orientation strategy by rank/column:
  Ranks 4-6:  pitch=1.57 (straight down), yaw=0
  Ranks 7-8:  pitch=1.09 (tilted, 1.57-0.48), yaw=0
  Ranks 1-3, cols A-D:  pitch=1.57, yaw=-1.57 (rotated left)
  Ranks 1-3, cols E-H:  pitch=1.57, yaw=+1.57 (rotated right)

## innate-skill: recalibrate_manual
- path: `/home/jetson1/innate-os/skills/recalibrate_manual.py`
- entrypoint: `/home/jetson1/innate-os/skills/recalibrate_manual.py`

Recalibrate Manual Skill - Human positions the arm above a top corner square
(A8 or H8), records the position, and recomputes the full board calibration
using square geometry with the other top corner held fixed.

## innate-skill: record_position
- path: `/home/jetson1/innate-os/skills/record_position.py`
- entrypoint: `/home/jetson1/innate-os/skills/record_position.py`

Record Position Skill - Record current arm FK position, save to file, and send as feedback.

## innate-skill: reset_chess_game
- path: `/home/jetson1/innate-os/skills/reset_chess_game.py`
- entrypoint: `/home/jetson1/innate-os/skills/reset_chess_game.py`

Reset Chess Game Skill - Resets the board state to the starting position.

## innate-skill: retrieve_emails
- path: `/home/jetson1/innate-os/skills/retrieve_emails.py`
- entrypoint: `/home/jetson1/innate-os/skills/retrieve_emails.py`

(no summary found)

## innate-skill: retrieve_emails_template
- path: `/home/jetson1/innate-os/skills/retrieve_emails_template.py`
- entrypoint: `/home/jetson1/innate-os/skills/retrieve_emails_template.py`

(no summary found)

## innate-skill: scan_for_objects
- path: `/home/jetson1/innate-os/skills/scan_for_objects.py`
- entrypoint: `/home/jetson1/innate-os/skills/scan_for_objects.py`

Skill that rotates the robot 360 degrees while scanning for objects using Gemini.

## innate-skill: send_email
- path: `/home/jetson1/innate-os/skills/send_email.py`
- entrypoint: `/home/jetson1/innate-os/skills/send_email.py`

(no summary found)

## innate-skill: send_picture_via_email
- path: `/home/jetson1/innate-os/skills/send_picture_via_email.py`
- entrypoint: `/home/jetson1/innate-os/skills/send_picture_via_email.py`

(no summary found)

## innate-skill: system_check
- path: `/home/jetson1/innate-os/skills/system_check.py`
- entrypoint: `/home/jetson1/innate-os/skills/system_check.py`

system_check — preflight that any orchestrator should run before acting.

What it checks (each is a dict {name, ok, level, detail}):
  ROS / sensors   : main + arm cameras fresh, depth, camera_info, arm state, odom
  Action + brain  : /execute_skill reachable, input_manager service alive,
                    /brain/tts has a subscriber, /brain/chat_in is being published-to
  Audio           : speaker Master volume readable; mic device free vs held
  Liveness        : arm joints plausible (no NaN, gripper present); a tiny base

## innate-skill: update_chess_state
- path: `/home/jetson1/innate-os/skills/update_chess_state.py`
- entrypoint: `/home/jetson1/innate-os/skills/update_chess_state.py`

Update Chess State Skill - Validates and applies a UCI move to the persisted
board state in ~/chess_game_state.json.

Called by the agent after every move (robot's own move or detected opponent move).

## innate-skill: xylophone_orchestrator
- path: `/home/jetson1/innate-os/skills/xylophone_orchestrator.py`
- entrypoint: `/home/jetson1/innate-os/skills/xylophone_orchestrator.py`

Closed-loop xylophone finder + player.

Runs 10 skill steps in sequence, each verifies its outcome from camera/arm
feedback before continuing. On miss, the step retries with a corrected
parameter (re-localise key, re-aim base, re-strike). The four building-block
skills the user named are dispatched through the /execute_skill action server;
the verification + correction steps run locally so we can read the camera
between each call.

## innate-agent: basic_agent
- path: `/home/jetson1/innate-os/agents/basic_agent.py`
- entrypoint: `/home/jetson1/innate-os/agents/basic_agent.py`

(no summary found)

## innate-agent: board_calibration_agent
- path: `/home/jetson1/innate-os/agents/board_calibration_agent.py`
- entrypoint: `/home/jetson1/innate-os/agents/board_calibration_agent.py`

(no summary found)

## innate-agent: chess_agent
- path: `/home/jetson1/innate-os/agents/chess_agent.py`
- entrypoint: `/home/jetson1/innate-os/agents/chess_agent.py`

(no summary found)

## innate-agent: demo_agent
- path: `/home/jetson1/innate-os/agents/demo_agent.py`
- entrypoint: `/home/jetson1/innate-os/agents/demo_agent.py`

(no summary found)

## innate-agent: herzog_directive
- path: `/home/jetson1/innate-os/agents/herzog_directive.py`
- entrypoint: `/home/jetson1/innate-os/agents/herzog_directive.py`

(no summary found)

## innate-agent: j3so_directive
- path: `/home/jetson1/innate-os/agents/j3so_directive.py`
- entrypoint: `/home/jetson1/innate-os/agents/j3so_directive.py`

(no summary found)

## innate-agent: security_guard_agent
- path: `/home/jetson1/innate-os/agents/security_guard_agent.py`
- entrypoint: `/home/jetson1/innate-os/agents/security_guard_agent.py`

(no summary found)
