"""Slow-loop experiment rewriter.

Three triggers feed one workflow with different priorities + budgets:
    1. Streak: 5x evt.attempt.failure
    2. Episode close: every ctl.trial.stop
    3. Operator: ctl.voice.task with experiment intent

Pipeline:
    trigger_aggregator -> window_capture -> oe_runner ->
        skill_tester (eval) -> harness_registry (record) ->
        promotion gate -> evt.{tree,skill}.promoted
"""
