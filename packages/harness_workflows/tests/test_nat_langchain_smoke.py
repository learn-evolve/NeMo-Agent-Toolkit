"""End-to-end NAT validation for the harness LangChain smoke workflow."""

from __future__ import annotations

import json
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[3]
CONFIG_PATH = REPO_ROOT / "examples" / "minimal_trial" / "configs" / "nat_langchain_smoke.yml"


def test_config_loads_through_nat_runtime():
    from nat.runtime.loader import load_config

    config = load_config(CONFIG_PATH)

    assert config.workflow.type == "sequential_executor"
    assert config.functions["harness_contract_summary"].type == "harness_contract_summary"


@pytest.mark.asyncio
async def test_langchain_sequential_executor_calls_harness_function():
    from nat.runtime.loader import load_workflow

    async with load_workflow(CONFIG_PATH) as session_manager:
        async with session_manager.run("validate harness contracts") as runner:
            result = await runner.result(to_type=str)

    payload = json.loads(result)
    assert payload["ok"] is True
    assert payload["missing_channels"] == []
    assert payload["channel_count"] >= 20
