"""Tests for the Anatomy module."""

import json
import os
import tempfile
from pathlib import Path

from harness_control.anatomy import Anatomy


def _write_json_anatomy(dir_: Path) -> Path:
    """Write a minimal anatomy.json under dir_; return its path."""
    p = dir_ / "anatomy.json"
    schema = {
        "capsules": [
            {"name": "base",  "parent": None,    "origin_xyz": [0.0, 0.0, 0.0],   "length": 0.10, "radius": 0.04},
            {"name": "link1", "parent": "base",  "origin_xyz": [0.0, 0.0, 0.05],  "length": 0.10, "radius": 0.04},
            {"name": "link2", "parent": "link1", "origin_xyz": [0.0, 0.0, 0.10],  "length": 0.10, "radius": 0.04},
            {"name": "tool",  "parent": "link2", "origin_xyz": [0.0, 0.0, 0.15],  "length": 0.05, "radius": 0.03},
        ]
    }
    p.write_text(json.dumps(schema))
    return p


def test_load_build_and_cache(tmp_path):
    """First load builds; second load comes from cache."""
    json_path = _write_json_anatomy(tmp_path)
    cache = tmp_path / "anatomy_test.pkl"
    a1 = Anatomy.load_or_build(bot_id="test", urdf_path=json_path, cache_path=cache)
    assert cache.exists(), "cache pickle should be written"
    assert a1.source == "json"
    assert len(a1.capsules) == 4
    a2 = Anatomy.load_or_build(bot_id="test", urdf_path=json_path, cache_path=cache)
    # Second load: same capsule names (verifies pickle round-trip).
    assert [c.name for c in a2.capsules] == [c.name for c in a1.capsules]


def test_self_collision_returns_sane_shape(tmp_path):
    """self_collision yields (str, str, float) tuples; non-adjacent pairs only."""
    json_path = _write_json_anatomy(tmp_path)
    cache = tmp_path / "anatomy_t2.pkl"
    a = Anatomy.load_or_build(bot_id="t2", urdf_path=json_path, cache_path=cache)
    pairs = a.self_collision([0.0, 0.0, 0.0, 0.0])
    assert isinstance(pairs, list)
    for tup in pairs:
        assert isinstance(tup, tuple) and len(tup) == 3
        a_name, b_name, dist = tup
        assert isinstance(a_name, str)
        assert isinstance(b_name, str)
        assert isinstance(dist, float)
    # Adjacent pairs (parent/child) excluded.
    names = {(a, b) for a, b, _ in pairs} | {(b, a) for a, b, _ in pairs}
    assert ("base", "link1") not in names
    assert ("link1", "link2") not in names


def test_force_rebuild_overwrites_cache(tmp_path):
    """force_rebuild=True ignores any stale cache."""
    json_path = _write_json_anatomy(tmp_path)
    cache = tmp_path / "anatomy_t3.pkl"
    Anatomy.load_or_build(bot_id="t3", urdf_path=json_path, cache_path=cache)
    # Now corrupt the cache.
    cache.write_bytes(b"not-a-pickle")
    a = Anatomy.load_or_build(
        bot_id="t3", urdf_path=json_path, cache_path=cache, force_rebuild=True
    )
    assert a.source == "json"
    assert len(a.capsules) == 4


def test_lazy_fallback_without_yourdfpy(monkeypatch, tmp_path):
    """Without yourdfpy, _try_urdf returns None and JSON fallback loads."""
    import sys

    # Ensure yourdfpy is not importable for this test.
    monkeypatch.setitem(sys.modules, "yourdfpy", None)
    json_path = _write_json_anatomy(tmp_path)
    cache = tmp_path / "anatomy_t4.pkl"
    a = Anatomy.load_or_build(bot_id="t4", urdf_path=json_path, cache_path=cache)
    assert a.source == "json"
    assert len(a.capsules) >= 4


def test_missing_path_falls_back_to_default_capsules(tmp_path):
    """A nonexistent URDF path → defaults are used (still a valid chain)."""
    cache = tmp_path / "anatomy_t5.pkl"
    a = Anatomy.load_or_build(
        bot_id="t5",
        urdf_path="/definitely/does/not/exist/maurice.urdf",
        cache_path=cache,
    )
    assert a.source in ("json", "urdf")
    assert len(a.capsules) >= 2
