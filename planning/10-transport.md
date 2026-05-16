# 5. Transport — Redis pub-sub & topic catalog

### 5.1 Why Redis

- Tiny dependency, available in apt, runs unprivileged.
- One process can subscribe to glob patterns (`obs.*`) — useful for the executor and the logger.
- Built-in keyspace + sorted-set primitives we'll need for the trial queue.
- JSON-encoded payloads → easy to inspect with `redis-cli monitor`.

We considered ZMQ (lower overhead, no broker) and ROS 2 (best fit for innate-os, heavy dep on harness side). Picking Redis matches your stated choice; the bridge keeps ROS interoperability.

Default endpoint: `redis://127.0.0.1:6379/0`, overridable via `HARNESS_REDIS_URL`.

### 5.2 Channel catalog (v0)

Naming: `<class>.<subject>[.<qualifier>]`. All payloads JSON.

| Channel               | Direction        | Payload schema (§8)                       | Cadence            |
| --------------------- | ---------------- | ----------------------------------------- | ------------------ |
| `obs.proprio`         | bridge → loop    | `ObservationFrame.proprio`                | **~200 Hz on maurice-01** (downsample to 10 Hz in loop) |
| `obs.image.cam_1`     | bridge → loop    | `ObservationFrame.image_ref` (path)        | **~14 Hz** (`/mars/main_camera/left/image_raw`) |
| `obs.image.cam_2`     | bridge → loop    | same                                       | **~30 Hz** (`/mars/arm/image_raw`) |
| `obs.semantic`        | cloud → loop     | `SemanticObs` (detections, poses)          | as available (stub) |
| `obs.ready`           | bridge → loop    | `{trial_id, t_robot_ready}`                | event              |
| `act.cmd`             | loop → bridge    | `Action`                                   | 10 Hz              |
| `act.replan_hint`     | executor → bridge | `Action` (one-shot override)              | event              |
| `ctl.trial.start`     | runner → loop    | `TrialSpec`                                | event              |
| `ctl.trial.go`        | runner → loop    | `{trial_id}`                               | event              |
| `ctl.trial.stop`      | runner → loop    | `{trial_id, cause}`                        | event              |
| `ctl.trial.result`    | loop → runner    | `TrialResult`                              | event              |
| `ctl.reset.request`   | loop → bridge    | `{trial_id, pose_target}`                  | event              |
| `evt.log`             | any → logger     | `LogEntry`                                 | high               |

Patterns the executor subscribes to: `obs.*`. Logger subscribes to `obs.*`, `act.*`, `ctl.*`, `evt.*` and tees to disk.

Bytes (images, rosbag chunks) **never go through Redis as payloads**. The bridge writes them to a shared tmpfs (e.g. `/tmp/harness-shm/<trial_id>/cam_1/<ts>.jpg`) and Redis carries the path. Eliminates the broker as a bottleneck.

---

