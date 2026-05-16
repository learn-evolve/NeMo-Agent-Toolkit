# prior-work-safety.md

## What's wrong

The safety/cord/interrupts code was written against a *shim* version of Spine that wasn't quite the real Spine. After merging, 23 tests fail across `test_safety_envelope.py`, `test_cord_state.py`, `test_interrupts.py`.

All failures fall into "field/method name mismatch with Spine schema". The code logic is correct; only the construction calls need updating.

## Specific bugs

### F1 — `SafetyVerdict.kind` does not exist
- **Where:** `safety_envelope.py` reads `verdict.kind` to dispatch (e.g. minimal envelope `if v.kind == "ok"`).
- **Reality:** Spine's `SafetyVerdict` field is named `verdict` (not `kind`).
  ```python
  class SafetyVerdict(_Frozen):
      verdict: Literal["ok", "clip", "abort", "warn"]
      reason: str | None = None
      clipped_vec: list[float] | None = None
  ```
- **Fix:** rename every `.kind` access in `safety_envelope.py` and its tests to `.verdict`. The factory methods `.ok()`, `.warn()`, `.abort()`, `.clip()` already exist on the class (added during integration).

### F2 — `CordState` requires `state` field
- **Where:** `cord_state.py:62` constructs `CordState(wrap_rad=0.0, last_reset=..., confidence=1.0)`.
- **Reality:** Spine's `CordState`:
  ```python
  class CordState(_Frozen):
      state: Literal["ok", "warn", "abort"]
      wrap_rad: float
      base_yaw_rad: float | None = None
      last_reset_t: float | None = None
  ```
- **Fix:** rebuild `cord_state.py`'s constructor calls. `CordState` has no `confidence` or `last_reset` field; if you need them, keep them as **private attributes on the `CordTracker` class**, not in the schema. The schema describes the persisted/wire-format state, not the tracker's bookkeeping. Map old → new:
  - `wrap_rad` → `wrap_rad` (unchanged)
  - `last_reset` → drop from schema; keep on tracker as `self._last_reset_t`
  - `confidence` → drop from schema; keep on tracker as `self._confidence`
  - **add:** `state` field, derived from `wrap_rad` vs thresholds (`"ok"` / `"warn"` / `"abort"`)

### F3 — `Interrupt` construction in tests
- **Where:** `test_interrupts.py` builds `Interrupt(level=N, source=..., cause=...)`.
- **Status after Spine fix S3:** `id` and `cause_hash` will auto-default. Re-run tests after Spine agent ships S1-S3; many of these should clear without code changes.
- **If still failing:** likely an enum / literal type mismatch. `level` is `InterruptLevel` IntEnum — pass `InterruptLevel.SYSTEM_FAULT`, not bare int 4. Update tests accordingly.

### F4 — `interrupts_dispatcher.py` event emission likely uses old channel names
- **Where:** anywhere the dispatcher publishes to `CORD_WARN` / `INTERRUPT_FIRED` etc.
- **Status:** these constants now exist as aliases in Spine (added during integration); should resolve once Spine agent moves them to `_aliases` or keeps them but tests them as aliases.

## What NOT to do

- Do **not** create a parallel "safety state" type. Use Spine's `CordState` schema for I/O; private fields on `CordTracker` for in-memory bookkeeping.
- Do **not** add `extra="allow"` to schemas.
- Do **not** touch `control/harness_control/schemas.py` — the Spine agent owns that. If you need a field added, raise it in your prior-work commit message; this round Spine has already shipped factory methods on `SafetyVerdict` and an `id` default on `Interrupt`.
- Do **not** drop tests — fix them.

## Acceptance test

```
cd control && unset PYTHONPATH AMENT_PREFIX_PATH
python3 -m pytest tests/test_safety_envelope.py tests/test_cord_state.py tests/test_interrupts.py tests/test_live_sweep.py tests/test_anatomy.py -q
```

Must end with `40 passed` (the count from the original Safety-agent's run).

## Files in scope

Edit:
- `control/harness_control/safety_envelope.py`
- `control/harness_control/cord_state.py`
- `control/harness_control/interrupts_dispatcher.py`
- `control/tests/test_safety_envelope.py`
- `control/tests/test_cord_state.py`
- `control/tests/test_interrupts.py`

Do not touch:
- `control/harness_control/schemas.py`, `channels.py`, `testing.py`, `bus_iface.py`, `shm_iface.py`, `config.py`, `ids.py`, `errors.py`, `contracts.py`, `cli.py`, `__init__.py`
- Anything outside `control/`.
