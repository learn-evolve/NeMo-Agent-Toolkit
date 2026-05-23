"""Postmortem analyzers + aggregator (Phase 1b stubs)."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator

from nat.builder.builder import Builder
from nat.builder.framework_enum import LLMFrameworkEnum
from nat.builder.function_info import FunctionInfo
from nat.cli.register_workflow import register_function
from nat.data_models.function import FunctionBaseConfig


def _stub_block(branch: str):
    async def _fn(input_message: str) -> str:
        return json.dumps(
            {"branch": branch, "preview": input_message[:240], "ok": True},
            sort_keys=True,
        )

    _fn.__name__ = branch
    return _fn


class TrajectoryAnalyzerConfig(FunctionBaseConfig, name="trajectory_analyzer"):
    pass


@register_function(
    config_type=TrajectoryAnalyzerConfig,
    framework_wrappers=[LLMFrameworkEnum.LANGCHAIN],
)
async def register_trajectory_analyzer(
    _config: TrajectoryAnalyzerConfig, _builder: Builder
) -> AsyncIterator[FunctionInfo]:
    yield FunctionInfo.from_fn(
        _stub_block("trajectory_analyzer"),
        description="Compares the observed trajectory against the expected.",
    )


class FailureClassifierConfig(FunctionBaseConfig, name="failure_classifier"):
    pass


@register_function(
    config_type=FailureClassifierConfig,
    framework_wrappers=[LLMFrameworkEnum.LANGCHAIN],
)
async def register_failure_classifier(
    _config: FailureClassifierConfig, _builder: Builder
) -> AsyncIterator[FunctionInfo]:
    yield FunctionInfo.from_fn(
        _stub_block("failure_classifier"),
        description="Categorizes the failure mode (timeout, perception, control, ...).",
    )


class SkillProposerConfig(FunctionBaseConfig, name="skill_proposer"):
    pass


@register_function(
    config_type=SkillProposerConfig,
    framework_wrappers=[LLMFrameworkEnum.LANGCHAIN],
)
async def register_skill_proposer(
    _config: SkillProposerConfig, _builder: Builder
) -> AsyncIterator[FunctionInfo]:
    yield FunctionInfo.from_fn(
        _stub_block("skill_proposer"),
        description="Drafts skill rewrites that would prevent the observed failure.",
    )


class NarratorRecapConfig(FunctionBaseConfig, name="narrator_recap"):
    pass


@register_function(
    config_type=NarratorRecapConfig,
    framework_wrappers=[LLMFrameworkEnum.LANGCHAIN],
)
async def register_narrator_recap(
    _config: NarratorRecapConfig, _builder: Builder
) -> AsyncIterator[FunctionInfo]:
    yield FunctionInfo.from_fn(
        _stub_block("narrator_recap"),
        description="J-3SO voiced summary of the trial.",
    )


class PostmortemAggregatorConfig(FunctionBaseConfig, name="postmortem_aggregator"):
    pass


@register_function(
    config_type=PostmortemAggregatorConfig,
    framework_wrappers=[LLMFrameworkEnum.LANGCHAIN],
)
async def register_postmortem_aggregator(
    _config: PostmortemAggregatorConfig, _builder: Builder
) -> AsyncIterator[FunctionInfo]:
    async def _aggregate(input_message: str) -> str:
        return json.dumps(
            {
                "summary": "stub postmortem report",
                "preview": input_message[:480],
            },
            sort_keys=True,
        )

    yield FunctionInfo.from_fn(
        _aggregate,
        description="Fuse parallel analyzer blocks into a single postmortem report.",
    )
