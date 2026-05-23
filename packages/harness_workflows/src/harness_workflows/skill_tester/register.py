"""Evaluator / skill tester NAT component."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator

from nat.builder.builder import Builder
from nat.builder.framework_enum import LLMFrameworkEnum
from nat.builder.function_info import FunctionInfo
from nat.cli.register_workflow import register_function
from nat.data_models.function import FunctionBaseConfig


class SkillTesterStubConfig(FunctionBaseConfig, name="skill_tester_stub"):
    system_prompt: str = ""


@register_function(
    config_type=SkillTesterStubConfig,
    framework_wrappers=[LLMFrameworkEnum.LANGCHAIN],
)
async def register_skill_tester_stub(
    config: SkillTesterStubConfig, _builder: Builder
) -> AsyncIterator[FunctionInfo]:
    async def _test(input_message: str) -> str:
        return json.dumps(
            {
                "eval": "stub",
                "passed": True,
                "prompt_loaded": bool(config.system_prompt),
                "preview": input_message[:240],
            },
            sort_keys=True,
        )

    yield FunctionInfo.from_fn(_test, description="Stub skill tester.")
