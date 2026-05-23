"""High-tier planner (port of /home/jetson1/agents/high-planner).

Phase 2 implements as NAT sequential_executor:
    analyzer (haiku) -> drafter (sonnet) -> validator (nano)
Writes runs/plans/<exp>.json + publishes ctl.plan.current.
"""
