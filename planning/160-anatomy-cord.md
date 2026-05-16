# 20. Anatomy-aware live-sweep & cord awareness

Replaces "solve offline IK for each waypoint" with "stream, try, retreat-if-unsafe." Encourages exploration *bounded* by a fast safety check.

### 20.1 Safety envelope

`harness_control/safety_envelope.py`:

```python
def check(qpos, qvel, world, intended_delta) -> Verdict:
    # Hard joint stops (URDF)
    # Soft joint stops (margin from hard)
    # Self-collision via capsule SDF over forward-kinematics
    # Ground plane collision (EE z >= z_floor)
    # Workspace ceiling / table edges (configurable)
    # Cord wrap > threshold
    # Returns: ok | warn | abort, with reason and a recovery_delta
```

Called by the fast executor every tick **before** publishing `act.cmd`. If `abort`, the executor emits a `safety_retreat` action that moves toward last-safe pose; if `warn`, scales the commanded velocity down.

URDF + capsules pre-baked into `state/anatomy_<bot>.pkl` on first boot; refreshed when URDF changes.

### 20.2 Exploration mode

Fast executor has two operating modes:

| Mode        | Behavior                                                                              |
| ----------- | ------------------------------------------------------------------------------------- |
| `disciplined` | Only emit actions inside skill's intended plan envelope. Default for `learned` skills. |
| `exploratory` | Allow LLM to propose deltas outside the plan, subject to safety envelope.            |

`exploratory` is opt-in per skill manifest. Used heavily during the data-collection phase (early exp) to widen the dataset; tightened later.

### 20.3 Cord-state estimator

Cords matter because Maurice is plugged in and a wrapping cord pulls or pinches.

`harness_control/cord_state.py`:

```python
@dataclass
class CordState:
    wrap_rad:   float       # signed cumulative base yaw since last "untangled"
    last_reset: float       # ts
    confidence: float       # decays as time since calibration grows
```

Estimator integrates base yaw (from `/odom` or wheel encoders) and tracks `wrap_rad`. Two thresholds, configurable in `state/cord_policy.yaml`:

- `wrap_warn_rad`  default `4π` (720°) — emits `evt.cord_warning`, narration urgency rises.
- `wrap_abort_rad` default `6π` (1080°) — safety envelope returns `abort`; fast loop forces a retreat.

Reset events:

- Explicit user directive (`{"kind":"cord_reset"}`).
- VLM-confirmed untangle (§20.5).
- Manual button on Maurice.

### 20.4 Live-sweep skill primitive

A new shared primitive in `innate-os/skills/_primitives/live_sweep.py` (additive — primitives live in `skills/`):

```python
def live_sweep(joint, direction, max_rad, step_rad=0.02, hz=20, on_event=None):
    """
    Stream small deltas on `joint` in `direction` until one of:
      • cumulative motion reaches max_rad
      • safety_envelope returns abort
      • on_event(obs) returns True
    No offline IK. Pure forward dribble with online abort.
    """
```

Used by:
- Initial skill exploration ("sweep j5 until you see the object move").
- Untangle skill (§20.5).
- Calibration ("sweep until end-effector visible to camera_2").

### 20.5 `untangle_from_cord` skill (peer-required)

This is the **integration test** for the peer-learning stack. The worker cannot see its own cord wrap; the watcher must guide.

Skill protocol:

1. Worker enters `untangle` mode → publishes `swarm.role.request{role=worker, skill="untangle_from_cord"}`.
2. Watcher accepts → positions self for back/base view (`live_sweep` on its base + arm until visible).
3. Watcher's VLM-aware analyzer estimates cord topology and direction of wrap:
   ```json
   {"wrap_dir":"ccw","est_wraps":2.4,"recommend":{"axis":"base_yaw","rad":-1.7}}
   ```
4. Watcher publishes correction on `swarm.narration.numeric` AND speaks via TTS: *"Maurice, rotate counterclockwise about 100 degrees."*
5. Worker's executor receives, applies as `live_sweep("base_yaw", -1, max_rad=2.0, on_event=watcher_confirms_untangled)`.
6. Worker streams motion. Watcher's analyzer publishes `swarm.cord.status` at 2 Hz.
7. When `est_wraps < 0.2` → watcher publishes `swarm.cord.untangled` + speaks *"You're clear."*
8. Worker stops, publishes `evt.cord_reset` → cord state estimator zeros out.
9. Both bots return to IDLE; trial result logged.

This skill is the first one we will ship end-to-end on the multi-stage plan (Stage H).

### 20.6 Skill anatomy template

New `innate-os/skills/_template/` adds these files (in addition to the basic ones in §7.2):

| File                       | Purpose                                                  |
| -------------------------- | -------------------------------------------------------- |
| `kinematics.yaml`          | Per-skill envelope overrides (tighter limits, no-go zones) |
| `requires.yaml`            | Required peer role: `solo` / `worker_only` / `worker+watcher` |
| `cord_policy.yaml`         | Per-skill cord thresholds (e.g., untangle skill ignores warn) |
| `narration_template.md`    | Prompt fragment the watcher LLM uses to phrase corrections |

---

