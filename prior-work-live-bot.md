# prior-work-live-bot.md — real-bot scout results

Live measurements taken against the Maurice bot (maurice-01) on the Jetson while plugged in and idle. Scripts live at `/home/jetson1/innate-os/scripts/scout/` per the directory constraint. Reflexive RTT test published zero-twist `/cmd_vel` only; the bot did not move.

## Environment

- Host: `maurice-01` (Jetson, Linux 5.15.148-tegra)
- ROS 2: Humble, sourced from `/opt/ros/humble/setup.bash`
- Python: 3.10 with `rclpy`, `numpy`, `PIL` (Pillow), `httpx`, `cv_bridge` all importable
- Ollama: **not installed** on this host
- Bot state: powered, no operator driving — `/cmd_vel` had no publishers during the inventory window

## Topic mapping (canonical -> actual)

| Brief name                       | Actual topic                            | Notes |
|----------------------------------|-----------------------------------------|-------|
| proprio (`/joint_states`)        | `/joint_states`                         | present, very fast |
| odom                             | `/odom`                                 | ~30 Hz |
| cmd_vel                          | `/cmd_vel`                              | no publisher when idle; scout publishes zero-twist |
| main camera (`/camera_1/image_raw`) | `/mars/main_camera/left/image_raw`   | 640x480 bgr8 |
| arm camera                       | `/mars/arm/image_raw`                   | 640x480 bgr8, 30 Hz |
| TF base->world                   | `odom -> base_link` (no `world` frame)  | `base_link` and `world` not in TF tree; used closest dynamic transform |

## Results (run 2026-05-16 22:11 UTC, on maurice-01)

| Measurement                                | Observed                  | Planning-doc claim       | Status        |
|--------------------------------------------|---------------------------|--------------------------|---------------|
| `/joint_states` rate (5 s)                 | **199.2 Hz** (n=599)      | 50 Hz (§5.2)             | OK (4x faster than assumed) |
| `/odom` rate (5 s)                         | 30.0 Hz                   | (unspecified)            | recorded      |
| `/cmd_vel` rate (5 s)                      | no publishers (bot idle)  | (unspecified)            | recorded      |
| `/mars/main_camera/left/image_raw` (5 s)   | 14.3 Hz                   | 10 Hz (§5.2)             | OK (exceeds)  |
| `/mars/arm/image_raw` (5 s)                | 30.5 Hz                   | (unspecified)            | recorded      |
| Reflexive RTT p50 (Python+rclpy, n=5838)   | **0.235 ms**              | ≤ 10 ms (§27.1)          | OK            |
| Reflexive RTT p95                          | 1.262 ms                  | ≤ 10 ms                  | OK            |
| Reflexive RTT p99                          | 3.044 ms                  | ≤ 10 ms                  | OK            |
| Reflexive RTT max                          | 9.618 ms                  | ≤ 10 ms                  | OK (one tick at edge) |
| Ollama time-to-first-token                 | N/A                       | ~50 ms (§37.2)           | N/A (ollama not installed; not in scope to install) |
| Ollama full action chunk                   | N/A                       | ~500 ms with grammar     | N/A (same)    |
| JPEG 224x224 @ Q75 encode time (mean of 5) | 6.29 ms (warm runs <1 ms; first run 26.9 ms cold) | (unspecified)  | recorded |
| JPEG bytes (mean of 5)                     | **8.77 KB**               | ~50 KB (§16.6)           | NEEDS-FIX (bandwidth claim overstated ~5.7x) |
| TF `odom`->`base_link` mean age (10 s)     | 3.10 ms                   | (unspecified)            | recorded      |
| TF `odom`->`base_link` max age (10 s)      | 22.31 ms                  | (unspecified)            | recorded      |

### Raw scout output (excerpts)

- `reflexive_tick.py --duration 30`: `samples=5838 duration_s=30.0  p50=0.235 ms  p95=1.262 ms  p99=3.044 ms  max=9.618 ms`
- `image_throughput.py`: per-frame `26.92, 0.71, 2.49, 0.70, 0.65` ms; bytes `8760, 8769, 8790, 8762, 8761`; src `640x480 bgr8`
- `ollama_latency.py`: `N/A: ollama not installed or no models present` (exit 0)
- TF age sampler: `samples=301 mean_age_ms=3.10 max_age_ms=22.31 min=1.16`

## Recommendations

- **Reflexive tier in pure Python is viable.** p99 = 3.0 ms with a single outlier at 9.6 ms; the 10 ms budget in §27.1 holds without C++/cython. The outlier is suspicious for GC/scheduling jitter — pin the loop to a real-time-priority thread (or isolate a CPU) before locking the design.
- **Update the planning-doc rate assumptions.** `/joint_states` runs at ~200 Hz (4x the §5.2 claim) and the main camera runs at ~14 Hz; size the bus, log cadence, and chunk horizons to those numbers, not 50 Hz / 10 Hz.
- **JPEG-bandwidth claim (§16.6) is conservative by ~5x.** 224x224 Q75 frames are ~8.8 KB, not 50 KB — at 5 Hz that's ~44 KB/s, opening room for higher resolution, higher Q, or a parallel arm-cam stream within the original budget.
- **Ollama tier (§26 / §37 / §38) is unmeasured on this host.** Re-run `ollama_latency.py` once a model is staged on a development host; do not commit timing decisions for the tactical tier until that happens.
- **No `world` frame exists in TF.** `tf2_echo base_link world` fails — the planning doc should reference `odom -> base_link` (or whichever map frame the localization stack actually publishes) instead of `world`.
