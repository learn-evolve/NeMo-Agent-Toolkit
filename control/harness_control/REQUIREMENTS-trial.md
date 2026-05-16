# Trial-runner agent dependencies

The trial-runner deliverables (trial_runner.py, episode_writer.py,
sensors_fake.py, robot_fake.py, sidecar_writers.py) require:

| Package    | Min version | Why                                                       |
|------------|-------------|-----------------------------------------------------------|
| h5py       | >=3.10      | Canonical innate-os episode.h5 layout (planning §8.6).    |
| numpy      | >=1.26      | dtype-strict arrays for action/qpos/qvel.                 |
| Pillow     | >=10.0      | JPEG decode for /observations/images/camera_{1,2}.         |
| pydantic   | >=2.0       | Already required globally; schemas imported via Spine.    |

Integration: fold these into `control/pyproject.toml` `[project.dependencies]`
alongside the Phase-1 list in planning §6.2 (redis, pydantic, numpy, h5py,
Pillow, opencv-python-headless, anthropic, ...). No new tier of deps.
