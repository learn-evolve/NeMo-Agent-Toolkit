# 40. Safety policy presets — `minimal` is default

§35's full envelope is appropriate for an industrial arm. For a small experimental bot where banging into things is the point, we use lighter presets. Three named presets, selected by `HARNESS_SAFETY_PRESET`:

### 40.1 `minimal` (default)

Designed for "let it try and fail."

| Check                       | Enforced? | Threshold                                           |
| --------------------------- | --------- | --------------------------------------------------- |
| Hardware E-stop (level 0)   | yes       | always                                              |
| Motor over-current          | yes       | per-driver default (motor will refuse)              |
| Joint **hard** limit        | yes       | URDF hard limits — motors hit endstop, we abort that joint only |
| Joint **soft** limit        | **no**    | not enforced; let the bot explore the envelope edge |
| Predictive self-collision   | **no**    | disabled                                            |
| Ground / floor collision    | **no**    | `HARNESS_SAFETY_FLOOR_Z_M=0.0`                      |
| Cord wrap WARN              | yes (log only) | 4π (720°) — log + TTS warn, do NOT abort       |
| Cord wrap ABORT             | yes       | 8π (1440°) — abort even under `minimal`             |
| Obs stale                   | tolerated to 200 ms | reflexive holds, no Mode H                |
| Peer abort                  | yes       | always honored                                      |
| User abort (voice / e-stop) | yes       | always honored                                      |

Effective behavior: **everything except hardware/cord/peer/user is "let it crash and retry"**. The skill's `failure()` predicate catches it; the runner retries.

### 40.2 `moderate`

Default for normal training. Adds:

- Joint soft limits (5° margin) — abort that joint only.
- Predictive self-collision via fast capsule SDF.
- Ground collision (`SAFETY_FLOOR_Z_M=0.02`).
- Cord wrap WARN at 4π aborts when combined with other risk signals.
- Obs stale tolerance reduced to 50 ms.

### 40.3 `strict`

For demos, public deployments, or when running with users present:

- All `moderate` checks.
- Velocity caps (per-joint qd_max scaled to 50%).
- Acceleration caps (per-joint qdd_max scaled to 30%).
- Pre-trial calibration check (URDF + capsules verified < 24 h old).
- Peer-required mode forces a watcher to be present before any trial.

### 40.4 Where the preset lives

`harness_control/safety_envelope.py` reads `HARNESS_SAFETY_PRESET` once at startup and instantiates one of three concrete envelope classes. Skills can override per-call via `requires.safety = "strict"` if a specific skill needs more (e.g., a skill involving the user's hands).

### 40.5 Updates to §35 interrupt levels

Under `minimal`:

- Level 1 (predictive envelope) collapses into level 4 (system fault) for self-collision and ground checks — they emit `failure_unstable` events instead of Mode H.
- Joint hard-limit hits stay level 1 (the motor itself enforces; we just record).
- Cord wrap WARN downgrades from level-1 to a `warn` log event (no Mode H).
- Cord wrap ABORT stays level 1 (we still don't want to break the wire).

Under `moderate`/`strict`, §35 applies as written.

### 40.6 The "let it fail" toggle

`HARNESS_LET_IT_FAIL=1` is the user-facing knob. When set:

- Reflexive layer downgrades all warn-level interrupts to log-only.
- Skill `failure()` predicates run regardless.
- Trial runner retries up to `HARNESS_SKILL_MAX_ATTEMPTS` regardless.
- Watcher's audible aborts still hit (peer authority preserved).

Set this to 0 in shared spaces.

---

