from __future__ import annotations

import json

from harness.inventory import (
    build_capability_inventory,
    write_capability_table_json,
    write_capability_table_markdown,
    write_codebase_pointers_file,
    write_full_oe_context,
    write_inventory_file,
    write_room_summary_file,
)


def test_inventory_exports_expected_context_files(tmp_path) -> None:
    paths = write_full_oe_context(tmp_path)

    names = {path.name for path in paths}
    assert {
        "available_capabilities.md",
        "capabilities.json",
        "capabilities_table.md",
        "room_summary.md",
        "codebase_pointers.md",
    } <= names

    capabilities = json.loads((tmp_path / "capabilities.json").read_text())
    names = {row["name"] for row in capabilities}
    assert "behavior-tree-runner" in names
    assert "prompt_refine" in names
    assert "high-planner" in names


def test_individual_inventory_writers_return_paths(tmp_path) -> None:
    writers = [
        write_inventory_file,
        write_capability_table_json,
        write_capability_table_markdown,
        write_room_summary_file,
        write_codebase_pointers_file,
    ]

    for writer in writers:
        out = writer(tmp_path / f"{writer.__name__}.out")
        assert out.is_file()
        assert out.read_text().strip()


def test_capability_inventory_markdown_mentions_core_runtime() -> None:
    text = build_capability_inventory()

    assert "skill: behavior-tree-runner" in text
    assert "skill: prompt_refine" in text
    assert "agent: high-planner" in text
