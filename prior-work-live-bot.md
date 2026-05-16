# prior-work-live-bot.md — real-bot scout results

Live measurements taken against the Maurice bot (maurice-01) on the Jetson while plugged in and idle. Scripts live at `/home/jetson1/innate-os/scripts/scout/` per the directory constraint. Reflexive RTT test publishes zero-twist `/cmd_vel` only; the bot does not move.

## Environment

- Host: `maurice-01` (Jetson Orin, JetPack R36.4.4, CUDA 12.6, Linux 5.15.148-tegra)
- ROS 2: Humble, sourced from `/opt/ros/humble/setup.bash`
- Python: 3.10 with `rclpy`, `numpy`, `PIL` (Pillow), `httpx`, `cv_bridge` all importable
- Ollama: **not installed** on this host (treat tactical-tier numbers in planning §26/§37/§38 as unverified)
- Bot state at sampling: powered, fully booted, brain stack running (cloud brain talking to `agent-v1.innate.bot`)
- Note: must `cd /opt/ros/humble && source setup.bash` from within `/opt/ros/humble/` — the script does a relative `. setup.sh` and fails from other cwds. Then `cd` to the scout dir to run the scripts.

## Topic mapping (canonical -> actual)

| Brief name                       | Actual topic                            | Notes |
|----------------------------------|-----------------------------------------|-------|
| proprio (`/joint_states`)        | `/joint_states`                         | present, very fast |
| odom                             | `/odom`                                 | ~30 Hz |
| cmd_vel                          | `/cmd_vel`                              | no publisher when idle; scout publishes zero-twist |
| main camera (`/camera_1/image_raw`) | `/mars/main_camera/left/image_raw`   | 640x480 bgr8 |
| main camera (compressed)         | `/mars/main_camera/left/image_raw/compressed` | available for bandwidth-sensitive consumers |
| main camera depth                | `/mars/main_camera/depth/image_rect_raw` | rectified depth from VPI |
| arm camera                       | `/mars/arm/image_raw`                   | 640x480 bgr8, 30 Hz |
| TF base->world                   | `odom -> base_link` (no `world` frame)  | `world` frame does not exist in TF |

## Results

### Run 1 (2026-05-16 22:11 UTC) — fresh boot

| Measurement                                | Observed                  | Planning-doc claim       | Status |
|--------------------------------------------|---------------------------|--------------------------|--------|
| `/joint_states` rate (5 s)                 | 199.2 Hz (n=599)          | 50 Hz (§5.2)             | OK (4x faster) |
| `/odom` rate (5 s)                         | 30.0 Hz                   | (unspecified)            | recorded |
| `/cmd_vel` rate (5 s)                      | no publishers (idle)      | (unspecified)            | recorded |
| main camera (5 s)                          | 14.3 Hz                   | 10 Hz (§5.2)             | OK |
| arm camera (5 s)                           | 30.5 Hz                   | (unspecified)            | recorded |
| Reflexive RTT p50 (Python+rclpy, n=5838)   | 0.235 ms                  | ≤ 10 ms (§27.1)          | OK |
| Reflexive RTT p95                          | 1.262 ms                  | ≤ 10 ms                  | OK |
| Reflexive RTT p99                          | 3.044 ms                  | ≤ 10 ms                  | OK |
| Reflexive RTT max                          | 9.618 ms                  | ≤ 10 ms                  | OK (edge) |
| JPEG 224x224 Q75 bytes (mean of 5)         | 8.77 KB                   | ~50 KB (§16.6)           | NEEDS-FIX (planning ~5.7x high) |

### Run 2 (2026-05-16 ~23:04 UTC) — after ~25 h uptime, full stack running

| Measurement                                | Observed                  | Planning-doc claim       | Status |
|--------------------------------------------|---------------------------|--------------------------|--------|
| `/joint_states` rate (`ros2 topic hz` win=100) | **194.5 Hz**             | 50 Hz (§5.2)             | OK (still ~4x faster) |
| Reflexive RTT p50 (n=2164, 12 s)           | 0.422 ms                  | ≤ 10 ms                  | OK |
| Reflexive RTT p95                          | 2.864 ms                  | ≤ 10 ms                  | OK |
| Reflexive RTT p99                          | 6.008 ms                  | ≤ 10 ms                  | OK |
| Reflexive RTT max                          | **19.091 ms**             | ≤ 10 ms (§27.1)          | **NEEDS-FIX (breached)** |
| JPEG 224x224 Q75 bytes (mean of 5)         | 8.72 KB                   | ~50 KB                   | confirmed (still ~5.7x high) |
| JPEG encode_ms (mean of 5)                 | 7.28 ms (cold 33.75; warm <1 ms) | (unspecified)     | recorded |

### Delta vs Run 1

- p50 worsened 0.235 → 0.422 ms (~1.8x). p99 6.008 vs 3.044 ms.
- Max RTT jumped 9.62 → **19.09 ms** — exceeds the §27.1 reflexive-tier budget. Bot is doing more work now (`brain_client_node` at PID 4708 has accumulated 4h+ CPU since boot).
- JPEG size stable (~8.7 KB regardless of load) — planning §16.6 50 KB claim is durably wrong.

## Findings & recommendations

1. **§27.1 budget likely lives, but not in pure async Python.** p50/p95/p99 are still well under 10 ms, but tail (max) breaks the budget under realistic load. Lock the reflexive loop to a real-time-priority thread or isolated CPU **before** committing to the design. C++/cython is a fallback, not a starting point.
2. **§5.2 rate assumptions still wrong.** `/joint_states` ~200 Hz, main camera ~14 Hz. Size bus/log/chunk for actual rates.
3. **§16.6 JPEG bandwidth claim is durably ~5.7x conservative.** At 5 Hz the stream is ~44 KB/s. Plenty of headroom for higher resolution, higher Q, or a parallel arm-cam stream — but commit to a number, not the placeholder.
4. **No `world` frame.** Planning doc should reference `odom -> base_link` (or whatever the localization stack publishes). `tf2_echo base_link world` fails.
5. **Ollama tier is unmeasured.** §26/§37/§38 timing claims remain hypothetical until a model is staged on a host with Ollama. Do not finalize tactical-tier decisions before that measurement.

## Followups for next iteration

- **Reflexive jitter root-cause.** Run the scout under `chrt -f 80` (or SCHED_FIFO) and pin to an isolated CPU; re-measure max. If still >10 ms, the budget needs to widen or the implementation needs to leave Python.
- **Planning §5.2, §16.6, §27.1 amendments.** Update those sections with the verified numbers and the "max RTT 19 ms under load" finding so downstream agents stop sizing against the old claims.
- **Stage Ollama on a dev host.** Once present, run `ollama_latency.py` and re-fill the N/A rows above.
