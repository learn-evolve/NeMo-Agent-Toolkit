# 7. Phase 2 — `~/innate-os` changes (skills / agents / cloud only)

Constraint: **we touch only `skills/`, `agents/`, and `ros2_ws/src/cloud/`.** Everything else (drivers, brain_client, urdf, launch files) stays untouched.

### 7.1 `agents/` — new entry point

```
innate-os/agents/
├── harness_agent.py                NEW. Thin wrapper that boots the harness control loop
│                                   inside the existing agent runner. ~50 lines.
├── basic_agent.py                  unchanged
├── chess_agent.py                  unchanged
└── ...
```

`harness_agent.py` does only this:

1. Reads its run config (which skill, which exp_id, dry-run or live).
2. Imports `harness_control.runner` from the harness symlink (`~/.learning-harness/innate-os/...` — wait, the harness lives outside; we add the harness `control/` path to PYTHONPATH).
3. Calls `runner.serve_executor()` which subscribes to `act.*` and emits robot commands by calling existing innate-os primitives.
4. Catches signals; on stop publishes `ctl.trial.stop`.

### 7.2 `skills/` — additive only

Add a `skills/_template/` that defines the "harness-compatible skill" contract:

```
skills/_template/
├── metadata.json                   filled with placeholders; matches existing schema
├── skill.py                        defines Skill class with .setup/.step/.success/.failure
├── reset.py                        defines reset behavior used by trial runner
├── success_criteria.py             pure-Python function: ObservationFrame -> bool
├── README.md
└── episodes/                       (created at runtime; not committed empty)
```

Existing skills (`wave`, `pick_socks`, etc.) **stay as they are**. The template is what `harness exp plan` writes for a new skill.

`Skill.step(obs)` returns either `Action` (continue) or `Plan` (the executor's local LLM may refine it). This is how "minor replan inside the skill" enters — the skill itself can return a coarse plan, and the fast loop refines it to micro-actions.

### 7.3 `ros2_ws/src/cloud/obs_bridge/` — NEW package

A new ROS 2 Python package. Its only job is to translate between ROS topics and Redis channels.

```
ros2_ws/src/cloud/obs_bridge/
├── package.xml
├── setup.py / setup.cfg
├── obs_bridge/
│   ├── __init__.py
│   ├── node.py                     main rclpy node
│   ├── obs_publishers.py           sub /joint_states, /odom, /camera/... → publish to redis
│   ├── act_subscribers.py          sub Redis act.cmd → publish /cmd_vel, call action servers
│   ├── reset_executor.py           handles ctl.reset.request via existing reset primitives
│   └── config.py                   topic ↔ channel mapping (yaml)
├── config/topic_map.yaml
└── launch/obs_bridge.launch.py
```

### 7.4 `ros2_ws/src/cloud/innate_cloud_msgs/` — additive

New message/service files:

| File                        | Purpose                                                       |
| --------------------------- | ------------------------------------------------------------- |
| `msg/SemanticObs.msg`       | VLM detections: array of `(label, bbox, conf, pose_optional)`. |
| `msg/VLATrajectory.msg`     | VLA-proposed joint or ee trajectory chunks.                    |
| `srv/StreamVision.srv`      | Start/stop a VLM stream session.                               |

Do **not** edit existing files — only add.

### 7.5 `ros2_ws/src/cloud/innate_vlm/` `innate_vla/` `innate_pose/` — NEW

Three sibling packages, all skeletons in Phase 2.0, real clients in Phase 2.x. Follow the existing `innate_uninavid` pattern (`ws_client.py` + `node.py` + `config/params.yaml`).

| Package         | What it does (when real)                                                          |
| --------------- | --------------------------------------------------------------------------------- |
| `innate_vlm`    | Stream JPEG frames to a remote endpoint (env-configurable). Republish `SemanticObs` on `~/detections`. Bridge mirrors to `obs.semantic` in Redis. |
| `innate_vla`    | Stream (RGB + lang instruction) to a remote VLA. Publish `VLATrajectory` on `~/traj`. Available to the fast executor as a high-quality "plan source". |
| `innate_pose`   | Stream RGBD to remote FoundationPose. Publish 6DoF object poses.                  |

All three accept an `endpoint_url` parameter; default endpoints are `http://localhost:0/` (stub-fail). This lets you point at private GPU instances or hosted services without touching code. Frame rate, JPEG quality, and a frame-skip ratio are all params.

### 7.6 `ros2_ws/src/cloud/innate_training_node` — additive only

Add a new service `~/submit_experiment` that takes a harness `run_id`, locates the skill dir, calls the existing `submit_skill` + `create_run` flow, and reports back. No changes to existing services.

### 7.7 What Phase 2 explicitly **does not** do

- No edits to `brain_client`, `maurice_bringup`, `maurice_msgs`, drivers, URDF, or launch files outside the new package.
- No new ROS topics on the canonical `/cmd_vel`, `/joint_states`, etc. — we read existing, we write existing.
- No replacement of `innate_training_node`'s submit flow.

---

