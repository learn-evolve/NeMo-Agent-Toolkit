# prior-work-live-bot.md — real-bot scout brief

## Goal

The Maurice bot is **plugged in and on right now**. Sample real ROS data and time the three-tier execution loop assumptions from `planning/190-realtime-tiers.md`. We need to know which timing claims hold and which need adjustment before writing more code against them.

## Constraint

**Skill code and persistent agents MUST live under `/home/jetson1/innate-os/`, not under `.learning-harness/`.** `.learning-harness/` is orchestration/development only. The scout writes its sampling scripts to `innate-os/scripts/scout/` and its findings to `.learning-harness/prior-work-live-bot.md` (this file — overwrite at the end).

## What to measure

For each, write the **observed value** plus a one-line note on whether the planning-doc assumption holds.

### L1 — Topic inventory + rates

- `ros2 topic list` — what's actually publishing?
- For each canonical proprio/image topic, run `ros2 topic hz` for 5 s and record Hz.
- Specifically: `/joint_states` (or whatever the proprio analogue is), `/camera_1/image_raw` (or whatever the camera is), `/odom`, `/cmd_vel`.
- Compare to planning.md §5.2 expectations: proprio @ 50 Hz, image @ 10 Hz.

### L2 — Reflexive tier budget (`planning/190-realtime-tiers.md` §27.1)

Write a small Python script (in `innate-os/scripts/scout/reflexive_tick.py`):

1. Subscribe to `/joint_states` via rclpy.
2. On each message: do a no-op safety check (e.g. `numpy.linalg.norm(qpos) < 100`) and immediately publish to `/cmd_vel` (zero twist).
3. Measure round-trip latency over 30 s; report p50, p95, p99 in ms.

The §27.1 claim is **≤ 10 ms cycle**. We need to know if Python+rclpy can hit that on this Jetson or whether we'll need C++/cython for the reflexive tier.

### L3 — Tactical tier budget (Ollama latency)

If Ollama is installed and a small model is loaded:

1. Build a `worker.v1` template-shaped prompt (see `planning/180-local-llm-template.md` §26.1) and POST it to `http://127.0.0.1:11434/api/generate` with `stream=true`.
2. Measure: (a) time to first token, (b) time to first complete JSON action, (c) time to a full 5-target chunk.
3. If Ollama isn't installed: report that. Do NOT install it; out of scope.

The §26 / §38 claims are ~100-250 ms for an action chunk with grammar-constrained decoding. We need to know baseline (no grammar) latency.

### L4 — Image throughput

Take 5 frames from `/camera_1/image_raw` (or equivalent), JPEG-encode to 224×224 @ Q75, measure encode time + bytes. Confirms our §16.6 bandwidth claim (~50 KB/frame at 5 Hz).

### L5 — Clock sync / TF freshness

`ros2 run tf2_ros tf2_echo` between `base_link` and `world` (or a useful pair). Record TF age over 10 s; report mean and max.

## Output

Overwrite this file (`prior-work-live-bot.md`) with a **results section** in this shape:

```markdown
## Results (run YYYY-MM-DD HH:MM, on maurice-01)

| Measurement                             | Observed       | Planning-doc claim     | Status              |
|-----------------------------------------|----------------|------------------------|---------------------|
| /joint_states rate (5 s)                | NN.N Hz        | 50 Hz                  | OK / NEEDS-FIX      |
| Reflexive RTT p50 (Python+rclpy)        | NN.N ms        | ≤ 10 ms                | OK / NEEDS-FIX      |
| Reflexive RTT p99                       | NN.N ms        | ≤ 10 ms                | OK / NEEDS-FIX      |
| Ollama time-to-first-token (3B model)   | NNN ms or N/A  | ~50 ms (§37.2)         | OK / NEEDS-FIX / N/A|
| Ollama full action chunk                | NNN ms or N/A  | ~500 ms with grammar   | OK / NEEDS-FIX / N/A|
| JPEG 224² @ Q75 encode time             | NN ms          | (unspecified)          | recorded            |
| JPEG bytes                              | NN KB          | ~50 KB                 | OK / NEEDS-FIX      |
| TF /base_link → /world max age          | NN ms          | (unspecified)          | recorded            |

## Recommendations

(1-3 bullets — keep tight)
```

If a step can't run (no Ollama, topic absent, rclpy fails to import), record that in the row and move on; don't block on it.

## Files in scope

Write under `innate-os/scripts/scout/`:
- `topic_inventory.sh` (bash)
- `reflexive_tick.py` (Python + rclpy)
- `ollama_latency.py` (Python + httpx)
- `image_throughput.py` (Python + rclpy + Pillow)

These belong in innate-os per the directory constraint. Add a one-line `innate-os/scripts/scout/README.md` explaining what they do.

Overwrite this file with the results table.

## What NOT to do

- Do **not** move the bot. No `/cmd_vel` publishes with non-zero values. Reflexive RTT test uses zero-twist.
- Do **not** install new packages on the Jetson.
- Do **not** push to GitHub. Local commits only.
- Do **not** edit anything under `.learning-harness/control/` or `.learning-harness/logging/`.

## Commit when done

`cd /home/jetson1/innate-os && git add scripts/scout/ && git commit -m "scout: live-bot timing measurements for planning/190-realtime-tiers.md"` (only if innate-os is a git repo with a remote you can push to — otherwise just commit locally).

Then `cd /home/jetson1/.learning-harness && git add prior-work-live-bot.md && git commit -m "scout results: live-bot timing on maurice-01"`.
