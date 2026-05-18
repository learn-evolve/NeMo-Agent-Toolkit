# INTERFACING — learning-harness ↔ innate-os

How the learning-harness sees and talks to the live robot tree at
`~/innate-os`. Current sources of truth:

- `~/.learning-harness/bin/harness` + `cmd/**/*.sh` — stack/bootstrap dispatchers
- `~/skills/**/SKILL.md` — per-skill bus contracts (git-backed; per-bot color)
- `~/.learning-harness/contracts/` — channel + event + routes schemas
- `~/innate-os/ros2_ws/src/cloud/obs_bridge/` — the ROS↔Redis bridge that
  owns every bot-facing channel
- `~/.learning-harness/vendor/innate-docs/` — public innate docs

> **Post-purge status (this doc is partly stale).** The harness-side
> Python packages (`control/`, `evolution/`, `logging/`) were deleted
> on purpose; see `CLAUDE.md`. The contract surface that survived is:
> §1 (mount), §2 (skill model on the innate side), §4 (bus channels —
> rewritten), §5 (ROS surface). Sections that still reference deleted
> modules — §3 (the harness Skill ABC), §6 (stack components that
> embedded purged Python), §7 (gap list overlapping with the purged
> code), and §8 (runbook for the deleted `harness exp …` verbs) —
> describe pre-purge state and need re-spec as part of the rewrite.
> Treat them as historical context, not current API.

---

## 1. The mount

| Path                                      | Type     | Owner          | Notes                                          |
| ----------------------------------------- | -------- | -------------- | ---------------------------------------------- |
| `~/.learning-harness/innate-os`           | symlink  | harness        | `harness mounts link` → `~/innate-os`          |
| `~/innate-os/`                            | dir      | innate product | live working tree, **never** written by harness |
| `state/mounts.conf`                       | conf     | harness        | `innate-os|$HOME/innate-os|innate-os`          |
| `state/refs.conf`                         | conf     | harness        | innate-inc git refs the harness force-syncs    |

Refs currently tracked (all under `~/.learning-harness/refs/<name>/`):
`innate-docs`, `graspgen`, `innate-uninavid`, `behavior-examples`, `act`,
`ros-websocket`, `mars-firmware`, `robohacks-utils`. See
`RECOMMENDATIONS.md` for the rationale and what should also land in
`innate-os/ros2_ws/src/`.

Hard rule: the harness reads `~/innate-os` and writes only to
`~/.learning-harness/{runs,state}`. If the symlink is missing,
`harness mounts link` re-creates it (run after every reboot / cleanup).

---

## 2. Skill model — three flavors, two loaders

innate-os has **three** distinct kinds of skill on disk; the harness only
recognizes **two**.

### 2.1 The three flavors

| Flavor          | Lives at                                  | Defined by                              | Example          |
| --------------- | ----------------------------------------- | --------------------------------------- | ---------------- |
| **innate code** | `~/innate-os/skills/<name>.py` (top-level) | `brain_client.skill_types.Skill`        | `arm_circle_motion.py`, `wave/` was originally one, etc. |
| **replay**      | `~/innate-os/skills/<name>/{metadata.json,episode_0.h5}` | `metadata.type = "replay"` | `wave` |
| **learned (ACT)** | `~/innate-os/skills/<name>/{metadata.json,*.pth}` | `metadata.type = "learned"` (`model_type = "act_policy"`) | (none right now in this checkout) |
| **closed_loop** *(harness-native)* | `~/innate-os/skills/<name>/{metadata.json,skill.py,reset.py,success_criteria.py,tests/}` | `metadata.type = "closed_loop"`, ships harness Skill ABC | `pick_socks/`, `_template/` |

The last row was **seeded into innate-os by the harness team** as the
reference closed-loop example. It uses an entirely different `Skill` class
shape than innate's own code-defined skills — see §3.

### 2.2 What `skill_loader.load_skill(name)` does

`control/harness_control/skill_loader.py`:

1. Resolves `<innate_os_root>/skills/<name>/`.
2. Reads `metadata.json`.
3. If `type == "replay"` (or `execution.model_type == "replay"`):
   returns a synthetic `ReplaySkill` that re-publishes the H5 action
   sequence.
4. Otherwise: `importlib`-loads `skill.py`, expects a class `Skill`,
   instantiates it, attaches `metadata` as `.metadata`.

**Not handled:** `type == "learned"` and innate-os's top-level
`<name>.py` code-defined skills. Loading either today raises `SkillError`
("no skill.py at …" or wrong `Skill` shape). See §7 for the gap.

---

## 3. The two `Skill` APIs (and why they are incompatible)

### 3.1 Harness Skill ABC (planning §38.1)

```python
class Skill:
    name: str
    requires: dict      # {"peer": "solo", "uses": [...]}
    sub_strategies: list[str]
    metadata: dict      # attached by loader

    def setup(self, ctx): ...
    def teardown(self, ctx): ...
    def perceive(self, obs) -> dict: ...
    def plan(self, perc, attempt, strategy) -> dict: ...
    def act(self, plan, obs) -> dict:   # {"kind":"joint","vec":[...],...}
        ...
    def success(self, obs, perc) -> bool: ...
    def failure(self, obs, perc) -> str | None: ...
    def on_attempt_end(self, outcome) -> dict:  # {"retry": bool, ...}
        ...
```

Driven by `trial_runner.TrialRunner` at 20 Hz, with retry + perturbation
per `metadata.retry_policy` and per-skill `reset.py` callable.

### 3.2 Innate Skill API (`brain_client.skill_types.Skill`)

```python
class Skill:
    mobility = Interface(InterfaceType.MOBILITY)   # auto-injected
    image    = RobotState(RobotStateType.LAST_MAIN_CAMERA_IMAGE_B64)

    @property
    def name(self): ...
    def guidelines(self): ...
    def execute(self, **kwargs) -> (str, SkillResult): ...
    def cancel(self) -> str: ...
    def _send_feedback(self, msg) -> None: ...
```

Driven by the cloud agent (BASIC) via the
`/execute_primitive` ROS2 action (see §5). One blocking `execute()` call,
graceful cancel, optional feedback strings.

### 3.3 The mismatch

The two ABCs share **nothing** — not the lifecycle, not the inner loop, not
the result shape. The harness has its own evaluation/retry/closed-loop
ideology; innate's is "one shot, cancellable, with feedback strings."

Implications:

- The harness cannot directly drive an innate code-defined skill.
- An innate skill cannot be plugged into `trial_runner` without a shim.
- The harness `_template/` is **the harness's template**, not innate's.
- Today, the only true cross-boundary skill the harness can run on the
  real bot is the `replay` family (`wave`), via `ReplaySkill` + the
  obs_bridge `act.cmd` → ROS topic translator (see §6, with caveats).

---

## 4. Bus model — Redis pub/sub channels

The bot side is fully owned by obs_bridge. Canonical channel + payload
definitions live in
`innate-os/ros2_ws/src/cloud/obs_bridge/config/topic_map.yaml` and the
publisher/subscriber modules under `obs_bridge/obs_bridge/`. (The
former harness-side `channels.py` was deleted with the rest of
`control/` — there is no longer a duplicate definition to drift.)

### Channels actually wired by obs_bridge today

| Channel              | Dir       | Producer                                             | Consumer                                             | Payload shape (JSON)                                                                                          |
| -------------------- | --------- | ---------------------------------------------------- | ---------------------------------------------------- | ------------------------------------------------------------------------------------------------------------- |
| `obs.proprio`        | bot → bus | `obs_publishers.ObsPublishers._tick_proprio` (50 Hz) | future `low-ingest` skill / `observe` / `reset`      | `{trial_id, seq, t_wall, proprio:{qpos, qvel, effort?, names, stamp, base_pose:[7], base_twist:[6]}}`        |
| `obs.image.cam_1`    | bot → bus | `obs_publishers._publish_image` (≤5 Hz, `/mars/main_camera/left/image_raw`) | same                                                | `{trial_id, seq, t_wall, stamp, path, encoding:"jpeg", width, height}` — JPEG path under shm                  |
| `obs.image.cam_2`    | bot → bus | same, `/mars/arm/image_raw`                          | same                                                | same shape                                                                                                    |
| `obs.ready`          | bot → bus | `reset_executor.ResetExecutor._emit_ready`           | `reset` skill                                       | `{trial_id, t_robot_ready}`                                                                                  |
| `act.cmd`            | bus → bot | `online-planner` / `low-executor` skills             | `act_subscribers.ActSubscribers._dispatch`           | Single Action OR chunk — see below                                                                            |
| `act.replan_hint`    | bus → bot | (advisory; do not use as an action channel)         | `act_subscribers._dispatch` (same dispatcher as `act.cmd`!) | technically same shapes as `act.cmd`; recommended **do not publish action payloads here**           |
| `ctl.reset.request`  | bus → bot | `reset` skill                                       | `reset_executor.ResetExecutor._handle`               | `{trial_id, pose_target}` — pose_target is free-form today                                                   |

**Action payload shapes on `act.cmd`** (dispatched by
`act_subscribers._dispatch` → `_apply_action` / `_tick_chunk`):

| Payload                                                              | Routed to                              | Status                            |
| -------------------------------------------------------------------- | --------------------------------------- | --------------------------------- |
| `{"kind":"twist","vec":[vx,vy,vz,wx,wy,wz]}`                         | `Twist` on `/cmd_vel`                   | works                             |
| `{"kind":"joint","vec":[...]}` / `{"kind":"cartesian","vec":[...]}`  | warn log only                           | not bridged — see §7.1            |
| `{"kind":"primitive","primitive":{"name":...,"args":{...}}}`         | info log only                           | not bridged — see §7.2            |
| `{"chunk":[{"dt_ms":N,"kind":...,"vec":[...]}, ...]}`                | latched; 50 Hz timer re-applies each step via `_apply_action` | chunked-twist works; chunked-joint/cartesian inherit §7.1 |

There is **no separate `act.chunk` channel** — chunks are detected by
payload shape on `act.cmd`. (Prior versions of this doc listed
`act.chunk`; that was always a fiction.)

### Continuous-planner channels (live; the primary BT↔planner interface)

Source of truth: `contracts/channels.yaml`. These are the channels the
BT planner uses to **signal** the continuous services and to **observe**
their state. The continuous services are documented in
[`../architecture.md`](../architecture.md).

| Channel | Dir | Producer | Consumer | Payload (JSON) |
|---|---|---|---|---|
| `ctl.task.set` | bus→bot | BT (`trial-loop`), `task_supervisor`, human | `goal_router` → ROS `/task/prompt` → `task_filter_node` | `{ts, color?, shape?, prompt?, crate_xyz?, meta?}` |
| `ctl.goal.override` | bus→bot | `task_supervisor`, `vlm_depth_guide`, human | `goal_router` → ROS `/arm_goal` + `/arm_goal_override_active` pulse → `sampling_controller` | `{x, y, z, qx?,qy?,qz?,qw?, frame_id?, meta?}` |
| `ctl.task.complete` | bot→bus | `task_supervisor` | `log-stream`, `mid-corrector:buffer`, BT `bus_wait` | `{ts, focus, next?, reason, elapsed_s}` |
| `evt.task.progress` | bot→bus | `task_supervisor` (~0.3 Hz) | `log-stream`, `mid-corrector:buffer` | `{ts, focus, elapsed_s, arm_state_age_s?, detection_age_s?, idx, cycle, refocuses, completes}` |
| `evt.stuck.detected` | bot→bus | `vlm_depth_guide` | `log-stream`, `mid-corrector:buffer` | `{ts, source, target?, ee_xyz?, stuck_for_s}` |
| `evt.attempt.failure` | bus→bus | BT (`bt-runner`), continuous services | `log-stream`, `on-streak: high-skill-author` | `{trial_id, attempt, reason}` |

The BT's idiom is **`bus_emit` → continuous service does work →
`bus_wait`**, with `bus_wait`'s `match: {focus: <color>}` filter to
discriminate between events for different active tasks. See
[`../bt-authoring.md`](../bt-authoring.md) for the pattern.

### Other live channels (lifecycle, logging)

- `ctl.trial.{start,go,stop,result}` — trial lifecycle. Routed per
  `routes.yaml` to `log-stream`, `bag-recorder`, `episode-close`,
  `high-postmortem`, `if-no-plan: high-planner`.
- `ctl.plan.{amend,applied,rejected,current}` — `mid-corrector` →
  `low-executor` validation → applied/rejected; `on-streak: 3 rejects` →
  `high-planner`.
- `evt.log` / `evt.annotate` — `~/skills/log-stream/`.
- `evt.interrupt.{fired,progressed,resolved}` — safety envelope.
- `swarm.*` — multi-bot, optional.

Every skill/service that reads Redis does so directly with
`redis.Redis.from_url(HARNESS_REDIS_URL)`. There is no bus abstraction
layer.

---

## 5. ROS2 surface used by the harness

From `innate-docs/software/advanced/ros2-reference.md` and verified against
`innate-os/ros2_ws/src/`.

| ROS topic / service / action          | Type                                  | Harness use |
| ------------------------------------- | ------------------------------------- | ----------- |
| `/cmd_vel`                            | `geometry_msgs/Twist`                | Wrist of `act.cmd kind=twist` → base motion |
| `/joint_states`                       | `sensor_msgs/JointState`             | Read into `obs.proprio` |
| `/odom`                               | `nav_msgs/Odometry`                  | Read into `obs.proprio` |
| `/mars/main_camera/left/image_raw`    | `sensor_msgs/Image`                  | Read into `obs.image.cam_1` |
| `/mars/arm/image_raw`                 | `sensor_msgs/Image`                  | Read into `obs.image.cam_2` |
| `/mars/arm/state`                     | `sensor_msgs/JointState`             | (not yet consumed by harness) |
| `/mars/arm/commands`                  | `std_msgs/Float64MultiArray`         | **NOT bridged** — see §7 |
| `/mars/arm/goto_js`                   | `maurice_msgs/srv/GotoJS`            | (not yet consumed by harness) |
| `/execute_primitive` (action)         | `brain_messages/ExecutePrimitive`    | (not yet consumed — would be the cleanest path for running innate code-defined skills) |
| `/execute_behavior` (action)          | `brain_messages/ExecuteBehavior`     | (not yet consumed — needed for learned/ACT and replay if going through innate's BehaviorServer) |
| `/get_available_primitives` (service) | `brain_messages/GetAvailablePrimitives` | (not yet consumed — useful for harness "list innate skills") |
| `/brain/reload_skills_agents` (service) | (innate)                            | (not yet consumed — needed if a harness PR edits a skill at runtime) |

---

## 6. Stack components — `harness up` map

`cmd/stack/up.sh` brings up the supporting stack in dependency order.
State is mirrored to `state/stack.json`.

```
redis (required) ──► obs_bridge (ROS, optional) ──► continuous (planner) ──► agents (optional)
```

| Component     | Backed by                                | Up command          | Brings what online |
| ------------- | ----------------------------------------- | ------------------- | ------------------ |
| `redis`       | natively installed `redis-server` (or docker `harness-redis`)  | `harness redis up`  | The bus |
| `obs_bridge`  | `ros2 launch obs_bridge obs_bridge.launch.py` | `harness up obs_bridge` | ROS↔Redis translator. Requires `source /opt/ros/humble/setup.bash` + the innate-os overlay. |
| **`continuous`** (tier 1) | 10 long-running services (see below) | `harness up continuous` | The **real planner** — these are the services the BT signals. |
| agents        | Python scripts in `~/innate-os/agents/`  | `harness agents start <name>` | The innate-side agents (`harness_agent`, `role_agent`, …) |
| `foxglove`    | `ros-humble-foxglove-bridge` | `harness foxglove up` | WebSocket bridge on `:8765` for live visualization |
| `claude-shim` | `bin/claude-shim` python service | `harness claude-shim up` | OpenAI-compatible facade over Claude CLI; consumed by `vlm_depth_guide` + OpenEvolve. |

### 6.1 The continuous-planner tier

`harness up continuous` brings the following services up in order. Each
gets a per-service pidfile in `state/agents/continuous/<name>.pid` and a
per-service log in `state/logs/stack/continuous-<name>.log`. ROS-based
services skip cleanly when `ros2` isn't on PATH.

| Service | Launch | Owns |
|---|---|---|
| `goal_router` | `python3 ~/skills/goal_router/skill.py` | redis `ctl.{goal.override, task.set}` → ROS `/arm_goal`, `/task/prompt`, `/arm_goal_override_active` |
| `task_supervisor` | `python3 ~/skills/task_supervisor/skill.py` | color-cycle state machine; emits `ctl.task.set`, `evt.task.progress`, `ctl.task.complete` |
| `base_explore` | `python3 ~/skills/base_explore/skill.py` | slew-limited `/cmd_vel` toward detections |
| `vlm_depth_guide` | `python3 ~/skills/vlm_depth_guide/skill.py` | EE-stall detector + claude-shim correction → `ctl.goal.override` |
| `task_filter_node` | `ros2 run maurice_perception task_filter_node …` | YOLO Detection3DArray → `/arm_goal`, gated by `/task/prompt` + override-active hold |
| `sampling_controller` | `ros2 run maurice_arm_planner sampling_controller …` | MPPI rollouts toward `/arm_goal`. Search idle/dwell env-overridable. |
| `perception_bridge` | `ros2 launch perception_bridge perception_bridge.launch.py` | cloud-perception ↔ ROS |
| `innate_logger` | `ros2 launch innate_logger logger.launch.py` | structured ROS event log |
| `innate_uninavid` | `ros2 launch innate_uninavid uninavid.launch.py` | nav safety (`/cmd_vel` → `/cmd_vel_scaled`) |
| `innate_training_node` | `ros2 run innate_training_node training_node` | training job management |

Skip the whole tier with `harness up --no-continuous`.

---

## 7. Gaps — what is missing or stubbed today

These are concrete TODOs surfaced while writing this doc. None of them
block planning + logging on `InMemoryBus`; all of them block "real bot
trials end-to-end."

### 7.1 obs_bridge does not bridge arm commands

`obs_bridge/act_subscribers.py:_apply_action` handles `kind=twist`
(→`/cmd_vel`). For `kind=joint` or `kind=cartesian` it logs a warning
and drops the message. The harness's `wave` ReplaySkill emits 6-DoF
`kind=joint` actions, which means `harness exp run wave` on a live bot
moves nothing.

**Fix:** in `obs_bridge/act_subscribers.py`, add a `Float64MultiArray`
publisher on `/mars/arm/commands` and route `kind=joint` to it. For
`kind=cartesian`, call the `/mars/arm/goto_js` service.

### 7.2 No loader path for learned (ACT) skills or innate code-defined skills

`skill_loader._load_real_skill` only knows the harness `Skill` ABC. To
plan trials against any of innate's first-party skills the harness needs
either:

- a **`LearnedSkillShim`** that wraps `metadata.type == "learned"` in
  the §38.1 ABC, with `act()` returning a `kind=primitive` action
  carrying the policy name + duration; or
- an **`InnateSkillProxy`** that wraps a code-defined `.py` skill and
  delegates each attempt to `/execute_primitive` (cleanest — re-uses
  innate's own execution path).

### 7.3 No real `cloud_clients` package

`pick_socks/skill.py` imports `harness_control.cloud_clients.vlm_stub`
and falls back to an inline stub when it is absent. `tests/test_cloud_stubs.py`
fails collection for the same reason. Either create the package
(`PoseStub`, `VLAStub`, `VLMStub`) or delete the failing test.

### 7.4 `harness exp run` uses `InMemoryBus`, not Redis

`lib/exp.sh::cmd_run` instantiates `InMemoryBus()`. The robot side
(obs_bridge) only reads from Redis. Two fixes are needed:

- Wire `RedisBus(url=settings.redis_url)` when redis is up.
- Add `--bus={memory,redis}` flag for explicit selection.

### 7.5 Trial runner has no real ROS handshake

There is no "wait for `obs.ready` from obs_bridge before publishing
`ctl.trial.go`" handshake in the runner. On a real bot, the runner can
race the reset_executor.

### 7.6 `wave` lacks `success_criteria.py` and `reset.py`

`runs/plans/*-wave.json` sets `success_criteria_ref:
skills/wave/success_criteria.py:succeeded`, but the file does not exist.
`ReplaySkill.success()` masks the gap (returns True when actions
exhausted), so trials silently "succeed." For honest replay
verification (e.g. did the arm actually reach end_pose?), a real
criterion is needed. Same for `reset.py` between attempts.

### 7.7 Hot reload not wired

innate exposes `/brain/reload_skills_agents`. The `pr_agent` /
`branch_manager` workflow can edit a skill and merge a PR, but nothing
in the harness calls the reload service afterwards. The bot keeps
running the old code until restart.

### 7.8 Test bug: `ReplaySkill.setup(trial=...)`

`control/tests/test_skill_loader.py:47` calls `skill.setup(trial=None)`
but the ABC takes `ctx`. Either rename the kwarg in the test or accept
`**kwargs` in `ReplaySkill.setup`. Trivial.

---

## 8. End-to-end runbook (today, with caveats)

```sh
# 0. Make sure the symlink and refs are healthy.
harness mounts link
harness refs sync

# 1. Bring up the supporting stack.
source /opt/ros/humble/setup.bash
source ~/innate-os/ros2_ws/install/setup.bash
harness up                       # redis + obs_bridge

# 2. (Optional) Foxglove for live viz.
harness foxglove up              # ws://<robot-ip>:8765 → app.foxglove.dev

# 3. Plan a 3-trial smoke against wave.
harness exp plan wave --n 3 --intent smoke

# 4. Run it. NOTE: today this hits InMemoryBus, not the bot.
harness exp run runs/plans/<...>-wave.json

# 5. Consolidate the result.
harness exp consolidate runs/exp-<id>
```

To make step 4 actually move the arm, fix §7.1 and §7.4 first. Until then,
the safe end-to-end test is:

- planner → trial_runner → JSON sidecars + `episode.h5` per trial,
- with InMemoryBus the actions never reach the bot,
- the bot stays stationary,
- you can inspect `runs/exp-<id>/trials/<...>/{trial.json, episode.h5,
  actions.jsonl, log.jsonl}` to confirm the harness side works.

The trial already in the tree
(`runs/exp-20260516T230520Z/trials/exp-20260516T230520Z-0001/`) is a
known-good example of this output.
