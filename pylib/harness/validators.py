"""Validation helpers expected by legacy skills."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from jsonschema import Draft202012Validator, ValidationError


def nonempty(value: Any, *, name: str = "value") -> tuple[bool, str]:
    try:
        return (len(value) > 0, "ok" if len(value) > 0 else f"{name} is empty")
    except TypeError:
        return (bool(value), "ok" if value else f"{name} is empty")


def required_fields(value: Mapping[str, Any], fields: Sequence[str]) -> tuple[bool, str]:
    missing = [field for field in fields if field not in value]
    if missing:
        return False, f"missing required fields: {missing}"
    return True, "ok"


def in_range(value: float, low: float, high: float, *, name: str = "value") -> tuple[bool, str]:
    ok = low <= value <= high
    return ok, "ok" if ok else f"{name}={value} outside [{low}, {high}]"


def under_timeout(elapsed_s: float, timeout_s: float, *, name: str = "operation") -> tuple[bool, str]:
    ok = elapsed_s <= timeout_s
    return ok, "ok" if ok else f"{name} took {elapsed_s:.3f}s > {timeout_s:.3f}s"


def matches_event_schema(payload: Mapping[str, Any], schema: Mapping[str, Any]) -> tuple[bool, str]:
    try:
        Draft202012Validator(dict(schema)).validate(dict(payload))
    except ValidationError as exc:
        return False, exc.message
    return True, "ok"
