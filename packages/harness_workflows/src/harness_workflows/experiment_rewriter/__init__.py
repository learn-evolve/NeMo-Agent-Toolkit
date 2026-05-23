"""Experiment rewriter — router_agent dispatches to one of three rewriters.

Triggers feed in via the bridge from:
  - on-streak (5x evt.attempt.failure on the same skill)
  - ctl.trial.stop
  - ctl.voice.task=experiment

The router LLM picks ONE of {tree_rewriter, skill_rewriter,
prompt_rewriter} based on the trigger payload, runs the chosen branch,
and writes a proposal to harness_registry (Phase 3).
"""
