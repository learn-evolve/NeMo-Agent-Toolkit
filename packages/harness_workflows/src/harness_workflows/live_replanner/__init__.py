"""Live replanner — fast 500ms-budget single-shot patch emitter.

Wraps a ``tool_calling_agent`` (or any small reasoning agent) in
``timeout_middleware`` so the workflow always returns within budget.
Output schema is a ``ctl.plan.amend`` payload validated by
``contracts/events.yaml#PlanAmend``.
"""
