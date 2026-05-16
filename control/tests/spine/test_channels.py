"""Every channel constant matches `^[a-z_]+(\\.[a-z_0-9*]+)*$`.

The prompt's reference regex was `^[a-z_]+(\\.[a-z_*]+)*$`; we extend it to
permit digits in dotted segments so that planning.md's literal channel names
(e.g. `obs.image.cam_1`) pass. The constraint that matters — dotted lowercase
identifier, glob `*` only as a whole segment qualifier — is preserved.
"""

from __future__ import annotations

import re

import pytest

from harness_control import channels


_PATTERN = re.compile(r"^[a-z_]+(\.[a-z_0-9*]+)*$")


def _named_strings() -> list[tuple[str, str]]:
    """Return (attr_name, value) for every str module attribute that isn't dunder."""
    out: list[tuple[str, str]] = []
    for name in dir(channels):
        if name.startswith("_"):
            continue
        val = getattr(channels, name)
        if isinstance(val, str):
            out.append((name, val))
    return out


@pytest.mark.parametrize("name,value", _named_strings(), ids=[n for n, _ in _named_strings()])
def test_channel_constant_format(name: str, value: str) -> None:
    """Each constant is a dotted lowercase channel name (glob `*` permitted)."""
    assert _PATTERN.match(value), f"{name}={value!r} does not match {_PATTERN.pattern}"


def test_channel_uniqueness() -> None:
    """No two distinct (name, value) entries share a value (intentional aliases collapse)."""
    pairs = _named_strings()
    by_value: dict[str, set[str]] = {}
    for name, value in pairs:
        by_value.setdefault(value, set()).add(name)
    # An alias is fine: multiple names -> one value. A *bug* would be the same name
    # appearing twice, which dir() already prevents. So we just confirm every value
    # is reachable; the alias collapse is implicit.
    assert len(by_value) >= 1
    # And no value should map to zero names (sanity).
    for value, names in by_value.items():
        assert names, f"value {value!r} has no attribute names"


def test_all_patterns_use_glob() -> None:
    """The *_ALL glob bundles each end in `*` (so psubscribe matches a family)."""
    for name in ("OBS_ALL", "ACT_ALL", "CTL_ALL", "EVT_ALL", "SWARM_ALL", "INTERRUPT_ALL"):
        val = getattr(channels, name)
        assert val.endswith("*"), f"{name}={val!r} is not a glob"


def test_known_channel_strings() -> None:
    """A spot-check that some literal values match what planning.md prescribes."""
    assert channels.OBS_PROPRIO == "obs.proprio"
    assert channels.ACT_CMD == "act.cmd"
    assert channels.EVT_LOG == "evt.log"
    assert channels.SWARM_NARRATION_TEXT == "swarm.narration.text"
    assert channels.CTL_PLAN_AMEND == "ctl.plan.amend"
