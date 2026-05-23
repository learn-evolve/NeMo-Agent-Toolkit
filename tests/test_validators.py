from __future__ import annotations

from harness import validators


def test_required_and_extra_fields_report_actionable_reasons() -> None:
    assert validators.required_fields({"a": 1, "b": 2}, ["a"]) == (True, "ok")
    assert validators.required_fields({"a": 1}, ["a", "b"]) == (
        False,
        "missing required field: b",
    )
    assert validators.required_fields([], ["a"])[1] == "expected mapping, got list"

    assert validators.no_extra_fields({"a": 1}, ["a", "b"]) == (True, "ok")
    assert validators.no_extra_fields({"b": 2, "a": 1}, ["a"]) == (
        False,
        "unknown fields: ['b']",
    )


def test_scalar_validators_cover_success_and_failure_paths() -> None:
    assert validators.is_type("x", str) == (True, "ok")
    assert validators.is_type(1, str) == (False, "expected str, got int")

    assert validators.in_range("1.5", 1, 2, name="score") == (True, "ok")
    assert validators.in_range("nan?", 1, 2, name="score") == (
        False,
        "score: 'nan?' not numeric",
    )
    assert validators.in_range(3, 1, 2, name="score") == (
        False,
        "score=3.0 out of [1, 2]",
    )

    assert validators.enum_value("go", ["go", "stop"], name="action") == (True, "ok")
    assert validators.enum_value("run", ["go", "stop"], name="action") == (
        False,
        "action='run' not in ['go', 'stop']",
    )

    assert validators.nonempty([1], name="items") == (True, "ok")
    assert validators.nonempty("", name="items") == (False, "items is empty")
    assert validators.under_timeout(0.1, 1.0) == (True, "ok")
    assert validators.under_timeout(1.0, 1.0) == (
        False,
        "duration=1.0s exceeded 1.0s",
    )


def test_matches_event_schema_validates_required_types_enums_and_extras() -> None:
    schema = {
        "required": ["event", "count"],
        "additionalProperties": False,
        "properties": {
            "event": {"type": "string", "enum": ["ready"]},
            "count": {"type": "integer"},
            "meta": {"type": "object"},
            "values": {"type": "array"},
            "ok": {"type": "boolean"},
            "score": {"type": "number"},
        },
    }

    payload = {
        "event": "ready",
        "count": 1,
        "meta": {},
        "values": [],
        "ok": False,
        "score": 0.5,
    }
    assert validators.matches_event_schema(payload, schema) == (True, "ok")
    assert validators.matches_event_schema({"count": 1}, schema) == (
        False,
        "missing required field: event",
    )
    assert validators.matches_event_schema({**payload, "event": 7}, schema) == (
        False,
        "event: expected string, got int",
    )
    assert validators.matches_event_schema({**payload, "event": "done"}, schema) == (
        False,
        "event: 'done' not in ['ready']",
    )
    assert validators.matches_event_schema({**payload, "extra": True}, schema) == (
        False,
        "unknown fields: ['extra']",
    )
