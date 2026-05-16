# prior-work-trial.md

## What's wrong

The trial runner, fake sensors/robot, and episode writer assumed an `InMemoryBus` interface that exposes `bus.published` for inspection (a list of every published `(channel, payload)` tuple). Spine's `InMemoryBus` does not currently expose that. Plus a few channel-name mismatches.

## Specific bugs

### T1 — `bus.published` not on Spine's `InMemoryBus`
- **Where:** `test_trial_runner.py:155`, `test_fakes.py:50–51`
- **Failure:** `AttributeError: 'InMemoryBus' object has no attribute 'published'.`
- **Fix:** the Spine agent will add it (see `prior-work-spine.md` S1). Rebase onto Spine after their commit lands; verify tests pass.

### T2 — channel-name reference for the image stream
- **Where:** `sensors_fake.py:140` publishes to `f"{OBS_IMAGE_PREFIX}.{cam}"` with `cam ∈ {cam_1, cam_2}`.
- **Status:** `OBS_IMAGE_PREFIX = "obs.image"` was added to `channels.py` during integration. Channel names match Spine's `OBS_IMAGE_CAM_1 = "obs.image.cam_1"`. No code change needed.
- **Validate:** assert that `f"{OBS_IMAGE_PREFIX}.cam_1" == OBS_IMAGE_CAM_1` somewhere in the tests.

### T3 — `test_trial_runner.py` expects canonical event order on `bus.published`
- **Where:** `tests/test_trial_runner.py:155`
- **Expected sequence:** `ctl.trial.start` → `ctl.trial.go` → ... → `ctl.trial.result`.
- **Fix:** with S1 in place, this should pass. If not, the trial_runner is publishing in a different order; align by §38.3.

### T4 — episode writer image-key naming (camera_1 vs cam_1)
- **Status:** confirmed correct. Innate-os's actual `episode_0.h5` uses `/observations/images/camera_1` (with `camera_`), not `cam_`. The bus channel names use `cam_1` (per §5.2). Both are intended.
- **No action.** But document this clearly in `episode_writer.py` so the next person doesn't "fix" it.

## What NOT to do

- Do **not** rewrite `H5EpisodeWriter`'s HDF5 layout. It matches `innate-os/skills/wave/episode_0.h5` exactly. The training pipeline depends on this byte-compatibility.
- Do **not** modify `control/harness_control/schemas.py`, `channels.py`, or `testing.py` — those belong to the Spine fix agent.
- Do **not** add new sidecar file kinds. The set in `sidecar_writers.py` matches §31.1; that's the contract.

## Acceptance test

```
cd control && unset PYTHONPATH AMENT_PREFIX_PATH
python3 -m pytest tests/test_trial_runner.py tests/test_fakes.py tests/test_episode_writer.py -q
```

Must end with `10 passed` (Trial agent's original count).

## Files in scope

Edit:
- `control/harness_control/trial_runner.py` (only if event ordering needs fix)
- `control/harness_control/sensors_fake.py`
- `control/harness_control/robot_fake.py`
- `control/harness_control/episode_writer.py` (probably no change)
- `control/harness_control/sidecar_writers.py` (probably no change)
- `control/tests/test_trial_runner.py`
- `control/tests/test_fakes.py`
- `control/tests/test_episode_writer.py`
- `control/tests/conftest.py` (only if a shim broke; usually no)

Do not touch:
- `control/harness_control/schemas.py`, `channels.py`, `testing.py`, `bus_iface.py`, `shm_iface.py`, `config.py`, `ids.py`, `errors.py`, `contracts.py`, `cli.py`, `__init__.py`
- `control/harness_control/safety_envelope.py`, `cord_state.py`, `interrupts_dispatcher.py`, `anatomy.py`, `live_sweep.py`
- Anything outside `control/`.
