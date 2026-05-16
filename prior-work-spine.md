# prior-work-spine.md

## What's wrong

The Spine (`control/harness_control/`) interfaces and the three downstream tiers (safety, trial, bus) drifted in three small ways. Downstream agents wrote against an inferred API; some fields/methods don't match Spine's actual shape.

## Specific bugs (with file:line evidence)

### S1 — `InMemoryBus.published` not exposed
- **Where used:** `control/tests/test_trial_runner.py:155`
- **Failure:** `AttributeError: 'InMemoryBus' object has no attribute 'published'. Did you mean: 'publish'?`
- **Fix:** add a `published: list[tuple[str, Any]]` attribute on `InMemoryBus` that records every (channel, payload) tuple sent via `publish()`. Read-only-ish (tests append-only); doesn't need to be lock-protected.

### S2 — channel alias duplicates fail uniqueness test
- **Where used:** `tests/spine/test_channels.py::test_channel_uniqueness`
- **Failure:** I added `CORD_WARN = EVT_CORD_WARN` aliases in `channels.py` after merge; uniqueness test counts attrs, sees the alias as a second hit at the same string, fails.
- **Fix options:**
  - (preferred) Move the six aliases (`CORD_WARN`, `CORD_ABORT`, `CORD_RESET`, `INTERRUPT_FIRED`, `INTERRUPT_PROGRESSED`, `INTERRUPT_RESOLVED`, `OBS_IMAGE_PREFIX`) into a new submodule `channels/_aliases.py` and re-export so they're not counted in the uniqueness test, **or**
  - rewrite the uniqueness test to dedupe by attribute name *and* value (alias counts once if it points at an existing constant).
  - **Recommend the second** — fewer files, makes "aliases are intentional" explicit.

### S3 — `Interrupt.id` is now optional, good — but downstream constructors also expect `cause_hash` to auto-derive
- **Where used:** `interrupts_dispatcher.py` constructs `Interrupt(level=N, source=..., cause=...)` without `cause_hash`.
- **Status:** I already made `id` default to a new ULID via `Field(default_factory=...)`. Currently `cause_hash` defaults to `None`.
- **Fix:** make `cause_hash` default to `sha1(cause)[:16]` when omitted. Use a `model_validator(mode="after")` so it's computed once at construction.

## What NOT to do

- Do **not** widen schemas to be permissive (`extra="allow"` etc). Keep them strict; downstream code adapts.
- Do **not** invent new schemas. Use what's in `schemas.py`. If a downstream agent needs a field that's not there, add it to the existing model with a sensible default.

## Acceptance test

```
cd control && unset PYTHONPATH AMENT_PREFIX_PATH
python3 -m pytest tests/spine/ -q
```

Must end with `148 passed` (or higher if you add tests).
