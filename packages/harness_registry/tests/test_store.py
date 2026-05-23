from __future__ import annotations

import sqlite3

import pytest

from harness_registry import RegistryStore


def test_store_initializes_documented_tables(tmp_path) -> None:
    db_path = tmp_path / "registry.db"
    store = RegistryStore(db_path)

    store.initialize()

    with sqlite3.connect(db_path) as conn:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
    assert {"rewrites", "skills_catalog", "bt_trees_catalog"} <= tables


def test_add_list_show_and_retire_rewrite(tmp_path) -> None:
    store = RegistryStore(tmp_path / "registry.db")
    rewrite = store.add_rewrite(
        trigger_kind="episode",
        trigger_payload_ref="runs/exp/triggers/1.json",
        captured_window_ref="runs/exp/windows/1/",
        artifact_kind="tree",
        artifact_path="trees/proposed/1.json",
        oe_iters=3,
        oe_score=0.42,
        eval_score=0.75,
        status="tested",
    )

    assert store.get_rewrite(rewrite.id).artifact_path == "trees/proposed/1.json"
    assert [r.id for r in store.list_rewrites(status="tested", artifact_kind="tree")] == [rewrite.id]
    assert store.list_rewrites(status="proposed") == []

    retired = store.retire_rewrite(rewrite.id, reason="regressed manipulation")
    assert retired.status == "retired"
    assert retired.retired_at is not None

    with sqlite3.connect(tmp_path / "registry.db") as conn:
        note = conn.execute("SELECT note FROM rewrite_notes WHERE rewrite_id = ?", (rewrite.id,)).fetchone()
    assert note == ("regressed manipulation",)


def test_missing_rewrite_raises_key_error(tmp_path) -> None:
    store = RegistryStore(tmp_path / "registry.db")

    with pytest.raises(KeyError):
        store.get_rewrite(999)
