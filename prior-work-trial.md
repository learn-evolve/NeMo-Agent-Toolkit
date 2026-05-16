# prior-work-trial.md

## Status: RESOLVED (2026-05-16)

Trial-tier tests are green: **10/10 passed** (target was 10 from original Trial agent run).

```
cd control && unset PYTHONPATH AMENT_PREFIX_PATH
python3 -m pytest tests/test_trial_runner.py tests/test_fakes.py tests/test_episode_writer.py -q
# 10 passed in 0.95s
```

## Original bugs (for history)

### T1 — `bus.published` not on Spine's `InMemoryBus`
- Fixed via Spine S1.

### T2 — image-channel naming (`OBS_IMAGE_PREFIX`)
- No code change needed. `OBS_IMAGE_PREFIX = "obs.image"` is in `channels.py` and `f"{OBS_IMAGE_PREFIX}.cam_1" == OBS_IMAGE_CAM_1` holds.

### T3 — canonical event order on `bus.published`
- `ctl.trial.start` → `ctl.trial.go` → ... → `ctl.trial.result` is the emitted order; the test passes.

### T4 — episode writer image-key naming (`camera_1` vs `cam_1`)
- Confirmed intentional. The HDF5 file uses `/observations/images/camera_1` to match `innate-os/skills/wave/episode_0.h5` byte-for-byte. Bus channel names use `cam_1`. **Do not "fix" this.**

## What still applies

- Do not rewrite `H5EpisodeWriter`'s HDF5 layout — the training pipeline depends on byte-compat with the wave episode.
- Do not modify Spine-owned files (`schemas.py`, `channels.py`, `testing.py`, etc.).
- Do not add new sidecar kinds beyond what §31.1 specifies.

## Followups for next iteration

None for Trial itself. Real-bot integration is tracked under `prior-work-live-bot.md`. The `live_sweep` primitive (planning §20.4) is being implemented in `innate-os/skills/_primitives/` — once that lands, a trial that exercises it end-to-end becomes possible.
