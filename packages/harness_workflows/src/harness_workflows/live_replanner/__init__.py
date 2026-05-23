"""Fast-loop replanner.

Subscribes obs.* (coalesced) + evt.bt.* and emits ctl.plan.amend
patches consumed by /home/jetson1/skills/low-executor.

Hard latency budget: 500 ms per decision. Model: nano-class.
Never writes to disk. Never spawns subprocesses.
"""
