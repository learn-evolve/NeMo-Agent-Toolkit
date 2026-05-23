"""Stub leaf for the live replanner.

Phase 3 swaps this for a real `reasoning_agent` over a fast nano LLM
guarded by `timeout_middleware`. The stub deterministically emits a
no-op `ctl.plan.amend` so the workflow can be loaded and the bridge
can be tested end-to-end.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator

from nat.builder.builder import Builder
from nat.builder.framework_enum import LLMFrameworkEnum
from nat.builder.function_info import FunctionInfo
from nat.cli.register_workflow import register_function
from nat.data_models.function import FunctionBaseConfig


class LiveReplannerStubConfig(FunctionBaseConfig, name="live_replanner_stub"):
    pass


@register_function(
    config_type=LiveReplannerStubConfig,
    framework_wrappers=[LLMFrameworkEnum.LANGCHAIN],
)
async def register_live_replanner_stub(
    _config: LiveReplannerStubConfig, _builder: Builder
) -> AsyncIterator[FunctionInfo]:
    async def _emit_amend(input_message: str) -> str:
        return json.dumps(
            {
                "trace_id": "stub-trace",
                "tier": "mid",
                "op": "adjust_param",
                "target": "noop",
                "value": None,
                "rationale": f"stub replanner on input: {input_message[:120]}",
            },
            sort_keys=True,
        )

    yield FunctionInfo.from_fn(
        _emit_amend,
        description="Stub live replanner that emits a no-op ctl.plan.amend.",
    )
