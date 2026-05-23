"""Perception scene VLM workflow.

This is the shared Codex-CLI VLM role consumed by planner, corrector,
postmortem and evaluator workflows. Phase 1 keeps it inert and
deterministic; Phase 2 wires the hardened Codex CLI adapter and image
reference handling.
"""
