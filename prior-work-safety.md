# prior-work-safety.md

## Status: MOSTLY RESOLVED (2026-05-16) — 35/40 target, `live_sweep` skill missing

Safety/cord/interrupts/anatomy tests are green: **35/35 passed**. The original target of 40 included `tests/test_live_sweep.py`, but `live_sweep` is a *skill primitive* per planning §20.4, not a harness module — so it lives in `innate-os/skills/_primitives/live_sweep.py` (in-flight as of 2026-05-16). The remaining 5 tests will land with that primitive.

```
cd control && unset PYTHONPATH AMENT_PREFIX_PATH
python3 -m pytest tests/test_safety_envelope.py tests/test_cord_state.py tests/test_interrupts.py tests/test_anatomy.py -q
# 35 passed in 0.23s
```

## Original bugs (for history)

### F1 — `SafetyVerdict.kind` → `.verdict`
- Fixed. The canonical field is `verdict: Literal["ok", "clip", "abort", "warn"]`. Factory methods `.ok() / .warn() / .abort() / .clip()` exist on the class.

### F2 — `CordState` schema mismatch
- Fixed. `CordState` now has `state: Literal["ok","warn","abort"]`, `wrap_rad`, `base_yaw_rad`, `last_reset_t`. Bookkeeping fields (`_confidence`, `_last_reset_t`) live on `CordTracker`, not in the schema.

### F3 — `Interrupt` construction
- Fixed via Spine S3. `id` and `cause_hash` auto-derive; tests pass `InterruptLevel.SYSTEM_FAULT`-style enums, not bare ints.

### F4 — channel alias use in dispatcher
- Fixed via Spine S2 — aliases are first-class.

## What still applies

- `CordState` schema is for I/O only. Tracker bookkeeping stays private.
- Schemas remain strict (`extra="forbid"` semantics).
- Do not touch Spine-owned files.

## Followups for next iteration

- **`live_sweep` primitive** — in flight; lives at `innate-os/skills/_primitives/live_sweep.py`. Once it lands and its 7+ tests pass, this file reaches the original 40-passed bar (35 harness + 5+ skill).
- Consider an integration test that drives `safety_envelope.check` from `live_sweep` against a fake URDF + fake odom to exercise the full retreat path. Lives in `innate-os/skills/_primitives/tests/`.
