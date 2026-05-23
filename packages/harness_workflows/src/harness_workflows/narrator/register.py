"""Narrator NAT component."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator

from nat.builder.builder import Builder
from nat.builder.framework_enum import LLMFrameworkEnum
from nat.builder.function_info import FunctionInfo
from nat.cli.register_workflow import register_function
from nat.data_models.function import FunctionBaseConfig


class NarratorStubConfig(FunctionBaseConfig, name="narrator_stub"):
    system_prompt: str = ""


@register_function(
    config_type=NarratorStubConfig,
    framework_wrappers=[LLMFrameworkEnum.LANGCHAIN],
)
async def register_narrator_stub(
    config: NarratorStubConfig, _builder: Builder
) -> AsyncIterator[FunctionInfo]:
    async def _narrate(input_message: str) -> str:
        return json.dumps(
            {
                "prompt_loaded": bool(config.system_prompt),
                "tts": f"(stub) Acknowledged: {input_message[:120]}",
            },
            sort_keys=True,
        )

    yield FunctionInfo.from_fn(_narrate, description="J-3SO-voiced narrator stub.")
