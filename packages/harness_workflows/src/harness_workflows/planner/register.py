"""NAT @register_function entry-points for the Mixture-of-Agents planner.

Default bodies emit deterministic placeholder responses so the workflow
YAML can be loaded and exercised end-to-end via ``nat run`` without
requiring the real LLM shims to be up. Real adapters plug in at the
function boundary.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import AsyncIterator

from nat.builder.builder import Builder
from nat.builder.framework_enum import LLMFrameworkEnum
from nat.builder.function_info import FunctionInfo
from nat.cli.register_workflow import register_function
from nat.data_models.function import FunctionBaseConfig
from pydantic import Field

# ── Proposer 1: Codex-as-VLM ───────────────────────────────────────────


class CodexVLMProposerConfig(
    FunctionBaseConfig, name="codex_vlm_proposer"
):
    """Shells out to `codex --yolo` with the latest camera frame paths.

    The CLI's stdout is treated as the proposer's scene description.
    When `codex` is not on PATH, the function returns structured
    unavailability so unit tests pass without the binary.
    """

    codex_binary: str = Field(default="codex", description="Codex CLI binary name.")
    extra_args: list[str] = Field(
        default_factory=lambda: ["--yolo"],
        description="Args appended to every invocation.",
    )
    prompt_prefix: str = Field(
        default=(
            "You are the J-3SO robot's vision. Describe the scene in 3 sentences "
            "and propose a skill chain to satisfy this goal. Goal: "
        ),
        description="Prepended to the user input before handing to Codex.",
    )


@register_function(
    config_type=CodexVLMProposerConfig,
    framework_wrappers=[LLMFrameworkEnum.LANGCHAIN],
)
async def register_codex_vlm_proposer(
    config: CodexVLMProposerConfig, _builder: Builder
) -> AsyncIterator[FunctionInfo]:
    async def _propose(input_message: str) -> str:
        if not shutil.which(config.codex_binary):
            return json.dumps(
                {
                    "proposer": "codex_vlm",
                    "available": False,
                    "scene": "(codex binary not installed)",
                    "proposal": None,
                }
            )
        import asyncio

        cmd = [config.codex_binary, *config.extra_args, "-p", config.prompt_prefix + input_message]
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await proc.communicate()
        return json.dumps(
            {
                "proposer": "codex_vlm",
                "available": True,
                "exit_code": proc.returncode,
                "stdout": stdout.decode(errors="replace"),
                "stderr_tail": stderr.decode(errors="replace")[-256:],
            },
            sort_keys=True,
        )

    yield FunctionInfo.from_fn(
        _propose,
        description=(
            "Codex-as-VLM proposer: invokes `codex --yolo` to describe the scene and "
            "suggest a skill chain. Stub returns availability info when Codex isn't installed."
        ),
    )


# ── Proposer 2: nano-LLM scribe ────────────────────────────────────────


class NanoLLMProposerConfig(
    FunctionBaseConfig, name="nano_llm_proposer"
):
    pass


@register_function(
    config_type=NanoLLMProposerConfig,
    framework_wrappers=[LLMFrameworkEnum.LANGCHAIN],
)
async def register_nano_llm_proposer(
    _config: NanoLLMProposerConfig, _builder: Builder
) -> AsyncIterator[FunctionInfo]:
    async def _propose(input_message: str) -> str:
        return json.dumps(
            {
                "proposer": "nano_llm",
                "available": True,
                "skill_chain": [{"skill": "stub", "params": {"goal": input_message}}],
            },
            sort_keys=True,
        )

    yield FunctionInfo.from_fn(
        _propose,
        description="Nano-LLM fast proposer: emits a one-step skill chain stub for tests.",
    )


# ── Proposer 3: reasoning-LLM critic ───────────────────────────────────


class ReasoningLLMProposerConfig(
    FunctionBaseConfig, name="reasoning_llm_proposer"
):
    pass


@register_function(
    config_type=ReasoningLLMProposerConfig,
    framework_wrappers=[LLMFrameworkEnum.LANGCHAIN],
)
async def register_reasoning_llm_proposer(
    _config: ReasoningLLMProposerConfig, _builder: Builder
) -> AsyncIterator[FunctionInfo]:
    async def _propose(input_message: str) -> str:
        return json.dumps(
            {
                "proposer": "reasoning_llm",
                "available": True,
                "skill_chain": [{"skill": "stub", "params": {"goal": input_message}}],
                "rationale": "stub rationale",
            },
            sort_keys=True,
        )

    yield FunctionInfo.from_fn(
        _propose,
        description="Reasoning-LLM proposer with rationale (stub).",
    )


# ── Aggregator that fuses the three blocks ──────────────────────────────


class PlanAggregatorConfig(FunctionBaseConfig, name="plan_aggregator"):
    pass


@register_function(
    config_type=PlanAggregatorConfig,
    framework_wrappers=[LLMFrameworkEnum.LANGCHAIN],
)
async def register_plan_aggregator(
    _config: PlanAggregatorConfig, _builder: Builder
) -> AsyncIterator[FunctionInfo]:
    async def _aggregate(input_message: str) -> str:
        # parallel_executor concatenates proposer blocks with "\n\n".
        return json.dumps(
            {
                "plan_id": "stub-plan-001",
                "exp_id": "stub-exp",
                "rationale": "stub aggregation",
                "trials": [
                    {
                        "trial_id": "stub-exp-0001",
                        "skill_chain": [{"skill": "stub", "params": {}}],
                    }
                ],
                "_inputs_preview": input_message[:240],
            },
            sort_keys=True,
        )

    yield FunctionInfo.from_fn(
        _aggregate,
        description="Aggregator that fuses parallel proposer outputs into a PlanResponse stub.",
    )
