"""Three rewriter branches the router_agent dispatches to (Phase 1b stubs)."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator

from nat.builder.builder import Builder
from nat.builder.framework_enum import LLMFrameworkEnum
from nat.builder.function_info import FunctionInfo
from nat.cli.register_workflow import register_function
from nat.data_models.function import FunctionBaseConfig


def _stub_branch(kind: str, description: str):
    async def _fn(input_message: str) -> str:
        return json.dumps(
            {"rewriter": kind, "trigger_preview": input_message[:240], "proposal_id": "stub"},
            sort_keys=True,
        )

    _fn.__name__ = kind
    _fn.__doc__ = description
    return _fn, description


class TreeRewriterConfig(FunctionBaseConfig, name="tree_rewriter"):
    pass


@register_function(
    config_type=TreeRewriterConfig,
    framework_wrappers=[LLMFrameworkEnum.LANGCHAIN],
)
async def register_tree_rewriter(
    _config: TreeRewriterConfig, _builder: Builder
) -> AsyncIterator[FunctionInfo]:
    fn, desc = _stub_branch(
        "tree_rewriter",
        "Rewrites a behavior-tree JSON: structural edits to trees/ via OE.",
    )
    yield FunctionInfo.from_fn(fn, description=desc)


class SkillRewriterConfig(FunctionBaseConfig, name="skill_rewriter"):
    pass


@register_function(
    config_type=SkillRewriterConfig,
    framework_wrappers=[LLMFrameworkEnum.LANGCHAIN],
)
async def register_skill_rewriter(
    _config: SkillRewriterConfig, _builder: Builder
) -> AsyncIterator[FunctionInfo]:
    fn, desc = _stub_branch(
        "skill_rewriter",
        "Rewrites a single skill (~/skills/<name>/skill.py) via OE.",
    )
    yield FunctionInfo.from_fn(fn, description=desc)


class PromptRewriterConfig(FunctionBaseConfig, name="prompt_rewriter"):
    pass


@register_function(
    config_type=PromptRewriterConfig,
    framework_wrappers=[LLMFrameworkEnum.LANGCHAIN],
)
async def register_prompt_rewriter(
    _config: PromptRewriterConfig, _builder: Builder
) -> AsyncIterator[FunctionInfo]:
    fn, desc = _stub_branch(
        "prompt_rewriter",
        "Rewrites a workflow's system_prompt or aggregator prompt via OE.",
    )
    yield FunctionInfo.from_fn(fn, description=desc)
