# Standard sweep trajectory library

Canned look-around motions. Hand-tuned for Maurice (5-DOF benchtop arm
with wrist camera). All joint trajectories respect the **coupled J1–J2
limit** — J1 is held in `[0.5, 1.5]` so J2 can dip below `-0.5` without
the firmware clamp kicking in.

| File | Kind | What it does | Use when |
|---|---|---|---|
| `room_swivel.json` | joint | J1 yaw pan 0.5 → 1.5 at safe shoulder height | Scope-out the workspace; the basic "look around" |
| `ground_serpentine.json` | joint | Low-z S-pattern with wrist tilted down (J4≈0.55) | Dense detection coverage across the bench |
| `four_corners.json` | joint | Visit FL, FR, BR, BL of the arc, return home | Fast "sample every region" before settling |
| `vertical_tilt.json` | joint | Wrist pitch sweep at fixed yaw | Objects at unknown height in one column |
| `spiral_outward.json` | cartesian_ee | Archimedean spiral from ready pose | Incrementally widen coverage after a null scan |

## Schema

```json
{
  "schema": "standard_trajectory/v1",
  "name": "<short id>",
  "description": "<what + when>",
  "kind": "joint" | "cartesian_ee",
  "frame": "base_link",            // cartesian only
  "duration_per_waypoint_s": 1.5,
  "waypoints": [
    // joint: [j1, j2, j3, j4, j5, gripper]
    // cartesian_ee: [x, y, z]
  ]
}
```

## Coupled J1–J2 constraint

Maurice's firmware clamps J2 to `≥ -0.5` when `J1 ≈ 0` (observed:
`[maurice_arm] Joint2 limited due to joint1=-0.000: requested -1.300,
clamped to -0.500`). Every joint trajectory here keeps J1 ∈ [0.5, 1.5]
so the shoulder can drop to -0.95 without clamping.

## Loader

These are read by `sampling_controller` when `generate_annealed`
returns zero feasible candidates. They are also addressable by skill
authors as a fallback:

```python
from pathlib import Path
import json, os

ROOT = Path(os.environ.get("HARNESS_ROOT", "~/.learning-harness")).expanduser()
LIB = ROOT / "state" / "arm_explore" / "standard_trajectories"
trajs = {p.stem: json.loads(p.read_text()) for p in LIB.glob("*.json")}
print(list(trajs.keys()))
```

Operators can drop in new sweeps as additional `*.json` files — the
loader picks them up by glob. Validate joint ranges before deploying
on hardware.

## Future

- Inverse-kinematics-pre-resolved joint paths for the `cartesian_ee`
  variants (so the controller doesn't have to solve IK on the fly).
- `lerobot` records of each trajectory so they can be used as
  fine-tune anchors.
- A small registry skill that the explorer asks for the "next" sweep
  when its candidate set is empty.
