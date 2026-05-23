"""Small inert NAT/LangChain smoke workflow backed by harness contracts."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator

from nat.builder.builder import Builder
from nat.builder.framework_enum import LLMFrameworkEnum
from nat.builder.function_info import FunctionInfo
from nat.cli.register_workflow import register_function
from nat.data_models.function import FunctionBaseConfig
from pydantic import Field

from harness_core.contracts.channels import load_channels


class HarnessContractSummaryConfig(FunctionBaseConfig, name="harness_contract_summary"):
    """Summarize the Redis channel contract for infrastructure smoke tests."""

    required_channels: list[str] = Field(
        default_factory=lambda: [
            "obs.proprio",
            "ctl.plan.amend",
            "ctl.trial.start",
            "ctl.trial.stop",
            "evt.log",
        ],
        description="Channel names that must exist in contracts/channels.yaml.",
    )


@register_function(
    config_type=HarnessContractSummaryConfig,
    framework_wrappers=[LLMFrameworkEnum.LANGCHAIN],
)
async def register_harness_contract_summary(
    config: HarnessContractSummaryConfig,
    _builder: Builder,
) -> AsyncIterator[FunctionInfo]:
    async def summarize_contract(input_message: str) -> str:
        registry = load_channels()
        names = set(registry.names())
        missing = [name for name in config.required_channels if name not in names]
        payload = {
            "ok": not missing,
            "input_preview": input_message[:120],
            "channel_count": len(names),
            "required_channels": config.required_channels,
            "missing_channels": missing,
        }
        return json.dumps(payload, sort_keys=True)

    yield FunctionInfo.from_fn(
        summarize_contract,
        description="Reads harness_core contracts/channels.yaml and returns a JSON channel-contract summary.",
    )
