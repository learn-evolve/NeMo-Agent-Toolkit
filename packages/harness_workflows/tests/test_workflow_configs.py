"""Validate every inert NAT workflow config registered by harness_workflows."""

from __future__ import annotations

from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[3]
WORKFLOW_ROOT = REPO_ROOT / "packages" / "harness_workflows" / "src" / "harness_workflows"


@pytest.mark.parametrize(
    "config_path",
    sorted(WORKFLOW_ROOT.glob("*/configs/config.yml")),
    ids=lambda p: p.parent.parent.name,
)
def test_workflow_config_loads_through_nat(config_path: Path) -> None:
    from nat.runtime.loader import load_config

    config = load_config(config_path)

    assert config.workflow is not None
    assert config.workflow.type in {"sequential_executor", "router_agent"}
    assert config.functions

