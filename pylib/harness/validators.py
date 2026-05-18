"""validators — `(ok, reason)`-returning checks used by skills and agents.

Each validator returns a tuple `(ok: bool, reason: str)`. They are
designed to be cited by name in a function's docstring so a reading
agent knows exactly what passing means. For example::

    def _on_amend(payload: dict) -> None:
        '''Validate + republish a ctl.plan.amend.

        Success: validators.required_fields and validators.matches_event_schema
                 both pass; ctl.plan.applied is published.
        Failure: any validator returns ok=False; ctl.plan.rejected is published
                 with the reason text from the failing validator.
        '''

All validators are pure (no side effects). They never raise — they
return a falsy verdict with a human-readable reason instead.

Keep this module dependency-free: no redis, no yaml, no anthropic. It
must be safe to import from a unit test or from the test-cycle without
the rest of the stack running.
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping, Sequence, Tuple


Verdict = Tuple[bool, str]


def required_fields(obj: Any, fields: Sequence[str]) -> Verdict:
    """obj is a mapping and contains every key in fields.

    Reason on failure: ``missing required field: <key>`` (first miss).
    """
    if not isinstance(obj, Mapping):
        return False, f"expected mapping, got {type(obj).__name__}"
    for k in fields:
        if k not in obj:
            return False, f"missing required field: {k}"
    return True, "ok"


def no_extra_fields(obj: Any, allowed: Iterable[str]) -> Verdict:
    """obj has no keys outside the allowed set."""
    if not isinstance(obj, Mapping):
        return False, f"expected mapping, got {type(obj).__name__}"
    extras = sorted(set(obj) - set(allowed))
    if extras:
        return False, f"unknown fields: {extras}"
    return True, "ok"


def is_type(value: Any, expected: type) -> Verdict:
    """value is an instance of expected (or one of expected if tuple)."""
    if isinstance(value, expected):
        return True, "ok"
    name = (
        expected.__name__
        if isinstance(expected, type)
        else "/".join(t.__name__ for t in expected)
    )
    return False, f"expected {name}, got {type(value).__name__}"


def in_range(value: float, lo: float, hi: float, *, name: str = "value") -> Verdict:
    """lo <= value <= hi (inclusive)."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return False, f"{name}: {value!r} not numeric"
    if v < lo or v > hi:
        return False, f"{name}={v} out of [{lo}, {hi}]"
    return True, "ok"


def enum_value(value: Any, allowed: Sequence[Any], *, name: str = "value") -> Verdict:
    """value is one of allowed."""
    if value in allowed:
        return True, "ok"
    return False, f"{name}={value!r} not in {list(allowed)}"


def matches_event_schema(obj: Any, schema: Mapping[str, Any]) -> Verdict:
    """Minimal JSONSchema-like check against contracts/events.yaml.

    Honors: required[], properties{type, enum}, additionalProperties=false.
    This intentionally mirrors low-executor's hand-rolled checker so the
    two stay drift-free. The full jsonschema library is overkill on the
    hot path.
    """
    if not isinstance(obj, Mapping):
        return False, "payload is not an object"
    for k in schema.get("required", []) or []:
        if k not in obj:
            return False, f"missing required field: {k}"
    props = schema.get("properties", {}) or {}
    for k, spec in props.items():
        if k not in obj:
            continue
        v = obj[k]
        t = spec.get("type")
        if t == "string" and not isinstance(v, str):
            return False, f"{k}: expected string, got {type(v).__name__}"
        if t == "integer" and not isinstance(v, int):
            return False, f"{k}: expected integer, got {type(v).__name__}"
        if t == "number" and not isinstance(v, (int, float)):
            return False, f"{k}: expected number, got {type(v).__name__}"
        if t == "boolean" and not isinstance(v, bool):
            return False, f"{k}: expected boolean, got {type(v).__name__}"
        if t == "object" and not isinstance(v, Mapping):
            return False, f"{k}: expected object, got {type(v).__name__}"
        if t == "array" and not isinstance(v, (list, tuple)):
            return False, f"{k}: expected array, got {type(v).__name__}"
        enum = spec.get("enum")
        if enum is not None and v not in enum:
            return False, f"{k}: {v!r} not in {enum}"
    if schema.get("additionalProperties") is False:
        extras = sorted(set(obj) - set(props))
        if extras:
            return False, f"unknown fields: {extras}"
    return True, "ok"


def nonempty(value: Any, *, name: str = "value") -> Verdict:
    """value is truthy (not None, not empty container, not empty string)."""
    if value:
        return True, "ok"
    return False, f"{name} is empty"


def under_timeout(elapsed_s: float, limit_s: float, *, name: str = "duration") -> Verdict:
    """elapsed_s < limit_s."""
    try:
        e = float(elapsed_s)
    except (TypeError, ValueError):
        return False, f"{name}: {elapsed_s!r} not numeric"
    if e < limit_s:
        return True, "ok"
    return False, f"{name}={e}s exceeded {limit_s}s"


__all__ = [
    "Verdict",
    "required_fields",
    "no_extra_fields",
    "is_type",
    "in_range",
    "enum_value",
    "matches_event_schema",
    "nonempty",
    "under_timeout",
]
