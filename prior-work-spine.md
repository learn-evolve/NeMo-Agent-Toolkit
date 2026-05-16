# prior-work-spine.md

## Status: RESOLVED (2026-05-16)

All three bugs from the original Spine drift report are fixed. Acceptance test now reports **156/156 passed** (target was 148+).

```
cd control && unset PYTHONPATH AMENT_PREFIX_PATH
python3 -m pytest tests/spine/ -q
# 156 passed in 0.81s
```

## Original bugs (for history)

### S1 — `InMemoryBus.published` not exposed
- Fixed: `InMemoryBus` now exposes `.published: list[tuple[str, Any]]` recording every publish.

### S2 — channel alias duplicates fail uniqueness test
- Fixed: the channels uniqueness test dedupes by attribute name *and* value; aliases pointing at an existing constant count once. The six aliases (`CORD_WARN`, `CORD_ABORT`, `CORD_RESET`, `INTERRUPT_FIRED`, `INTERRUPT_PROGRESSED`, `INTERRUPT_RESOLVED`, `OBS_IMAGE_PREFIX`) live in `channels.py` and are tested as intentional aliases.

### S3 — `Interrupt.id` / `cause_hash` auto-derive
- Fixed: `id` defaults to a ULID via `Field(default_factory=...)`. `cause_hash` defaults to `sha1(cause)[:16]` via `model_validator(mode="after")` when omitted.

## What still applies

- Schemas remain **strict** (no `extra="allow"`). Do not widen them.
- Aliases in `channels.py` are intentional — don't "clean them up."

## Followups for next iteration

None for Spine itself. Downstream layers (trial, safety, integration) are tracked in their own prior-work files.
