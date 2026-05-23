"""Phase 1b stub for skill_author."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator

from nat.builder.builder import Builder
from nat.builder.framework_enum import LLMFrameworkEnum
from nat.builder.function_info import FunctionInfo
from nat.cli.register_workflow import register_function
from nat.data_models.function import FunctionBaseConfig


class SkillAuthorStubConfig(FunctionBaseConfig, name="skill_author_stub"):
    pass


@register_function(
    config_type=SkillAuthorStubConfig,
    framework_wrappers=[LLMFrameworkEnum.LANGCHAIN],
)
async def register_skill_author_stub(
    _config: SkillAuthorStubConfig, _builder: Builder
) -> AsyncIterator[FunctionInfo]:
    async def _author(input_message: str) -> str:
        return json.dumps(
            {"skill_proposal": "stub", "preview": input_message[:240]},
            sort_keys=True,
        )

    yield FunctionInfo.from_fn(_author, description="Stub skill author.")
