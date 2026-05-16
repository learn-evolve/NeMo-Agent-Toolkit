# 16. Bot-to-bot peer learning (multi-agent)

Two Maurice bots take turns: one **worker** acts, one **watcher** observes and narrates. They are physically co-located, audibly communicate, and share data digitally. The harness facilitates turn-taking and frame calibration. Either bot can be either role.

### 16.1 Bot identity

Per-bot env, set in `~/.learning-harness/state/identity.env`:

```sh
HARNESS_BOT_ID=maurice-01            # unique per Jetson
HARNESS_BOT_DISPLAY_NAME="Maurice"   # what TTS calls itself
HARNESS_PEER_BOT_IDS=maurice-02      # comma-separated
```

Every swarm message carries `src` and `dst` (or `*`). All `obs.*` / `act.*` / `ctl.*` channels are still local to each bot. A new `swarm.*` family crosses bots.

### 16.2 Swarm bus (cross-bot transport)

Local bus stays Redis-on-Jetson. Cross-bot bus is **MQTT** running on one bot (or a third box) accessible over Tailscale (already in your openclaw config). Why MQTT not Redis-over-Tailscale:

- Designed for unreliable-network multi-subscriber pubsub.
- QoS levels (1 = at-least-once) for important events.
- Last-will message so a dropped bot is detectable.
- Auth via mTLS or username/password — fits the Innate service-key pattern.

A small `swarm_bridge.py` daemon per bot mirrors selected local channels into MQTT and vice versa:

| Local Redis pattern | ↔ | MQTT topic                                  |
| ------------------- | - | ------------------------------------------- |
| `swarm.role.*`      |   | `bots/<src>/role/*`                         |
| `swarm.turn.*`      |   | `bots/<src>/turn/*`                         |
| `swarm.narration.*` |   | `bots/<src>/narration/*`                    |
| `swarm.user.*`      |   | `swarm/user/*`                              |
| `obs.image.cam_1` (mirrored only when worker) | | `bots/<src>/preview/cam_1` (1 Hz, downsized) |
| `obs.proprio` (mirrored only when worker) |   | `bots/<src>/proprio` (5 Hz)                 |

Bandwidth: full image stream stays local; the swarm bus only sees low-rate previews. High-fidelity exchange goes through HF dataset push (§16.6), not the live wire.

### 16.3 Role state machine

Each bot runs a `role_agent.py` (new, in `innate-os/agents/`) that holds the role state:

```
                 ┌──────────┐
   boot ────────►│   IDLE   │
                 └────┬─────┘
              swarm.role.request{role=worker}
                      ▼
                 ┌──────────┐    peer ack
                 │ NEGOTIATE│◄────────────
                 └────┬─────┘
                      ▼
                ┌───────────┐ ctl.trial.go    ┌──────────┐
                │  WORKER   │────────────────►│ EXECUTING│
                └───────────┘                 └────┬─────┘
                      ▲                            │ trial.stop
                      │  swarm.turn.done           ▼
                      └───────── ┌──────────┐ ◄────┘
                                 │  IDLE    │
                                 └──────────┘
                ┌───────────┐
                │  WATCHER  │  (mirror state machine; sees worker's previews + own cams)
                └───────────┘
```

Default policy: alternate after every N trials (N=10 by default). On `swarm.role.request{role=watcher}` from peer, current worker yields after the current trial completes — never mid-trial. Override possible via `swarm.user.directive`.

### 16.4 Narration agent (watcher side)

When a bot is **watcher**, a new agent `watcher_agent.py` runs in `innate-os/agents/`:

1. Receives peer's `bots/<peer>/preview/*` and `bots/<peer>/proprio` from MQTT (plus its own cameras pointed at peer).
2. Maintains an estimate of peer's end-effector pose **in shared world frame** (§16.5).
3. Runs a small VLM (local or remote) on its own camera every 1 s → "object detected at (x, y, z)".
4. Computes diagnostic deltas: gap-to-target, joint-near-limit, base drift, cord-wrap status.
5. Emits two streams:
   - **`swarm.narration.text`** — natural-language one-liners. Example: *"Maurice, your gripper is five centimeters to the left of the sock. Lower by three."*
   - **`swarm.narration.numeric`** — structured. Example:
     ```json
     {"src":"maurice-02","ts":1715890245.1,"corrections":{
        "ee_translation_m":[0.05,0.0,-0.03],
        "joint_deltas_rad":{"j5":-0.12},
        "warnings":["cord_wrap_540deg","near_joint_limit:j2"]}}
     ```
6. Text goes to local TTS (§18.2) so the worker physically hears it. Numeric goes to worker's `obs.semantic` channel and is included in the next fast-loop prompt.

### 16.5 Frame calibration ("they are the same")

Two bots, two world frames. We need a **shared reference frame** so coordinates are mutually intelligible.

**Calibration ceremony** at session start, run once per (location, day) by `harness swarm calibrate`:

1. Place an AprilTag fiducial in view of both bots (or use a tag on each bot's base).
2. Each bot detects the fiducial → `T_base_tag^bot`.
3. Solve for `T_bot01_bot02 = T_bot01_tag · T_tag_bot02^-1`.
4. Persist to `state/calibration.yaml` with timestamp.

Refresh: re-run if either bot moves base > 5 cm or > 5° since last ceremony, or every 8 h. Stale > 24 h → narration is downgraded to "approximate" mode.

All narration uses **world frame**. Each bot converts to its own base frame before commanding.

### 16.6 Cross-bot data sharing

Two channels:

- **Live preview (low fidelity).** MQTT preview topic at 1 Hz, JPEG ≤ 50 KB. Enough for narration; not enough for training. (Scout measured 224×224 Q75 ≈ **8.8 KB**, ~5× under the 50 KB cap — room to bump resolution or run two preview streams.)
- **Post-trial publish (high fidelity).** After each trial, the worker pushes the episode .h5 and the rosbag to the HF dataset for this skill. The watcher's role_agent watches for `dataset_revision` events from HF and pulls down the latest. Net: each bot can replay any trial the other has done.

The watcher can also "see itself" by pulling its own peer's preview while it's the worker. The HF push is what lets either bot review past trials offline.

### 16.7 Shared-skill propagation

When a skill on bot-01 is promoted (PR merged on `main`), bot-02 picks it up by:

1. Watching HF model repo for new revision (or git poll on innate-os/main).
2. Running an eval pass on its own hardware (small N, default 10 trials).
3. If its eval matches bot-01's claim within ±5pp, accepts the skill and continues.
4. If it diverges, opens an issue tagged `peer-divergence` with the eval gap. Skill is **not auto-rolled-back** — humans decide. This catches "the new skill only works on bot-01's specific kinematics."

---

