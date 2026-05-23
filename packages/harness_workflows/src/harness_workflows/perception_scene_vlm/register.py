"""Perception scene VLM NAT component stubs."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator

from nat.builder.builder import Builder
from nat.builder.framework_enum import LLMFrameworkEnum
from nat.builder.function_info import FunctionInfo
from nat.cli.register_workflow import register_function
from nat.data_models.function import FunctionBaseConfig


class PerceptionSceneVLMConfig(FunctionBaseConfig, name="perception_scene_vlm"):
    """Inert scene interpreter until the Codex VLM adapter lands."""

    system_prompt: str = ""


@register_function(
    config_type=PerceptionSceneVLMConfig,
    framework_wrappers=[LLMFrameworkEnum.LANGCHAIN],
)
async def register_perception_scene_vlm(
    _config: PerceptionSceneVLMConfig,
    _builder: Builder,
) -> AsyncIterator[FunctionInfo]:
    async def describe_scene(input_message: str) -> str:
        return json.dumps(
            {
                "role": "perception_scene_vlm",
                "ok": True,
                "prompt_loaded": bool(_config.system_prompt),
                "scene": "stub scene description",
                "target_candidates": [],
                "evidence": [{"kind": "input_preview", "value": input_message[:160]}],
            },
            sort_keys=True,
        )

    yield FunctionInfo.from_fn(
        describe_scene,
        description="Inert Codex VLM scene interpreter stub with structured evidence.",
    )
