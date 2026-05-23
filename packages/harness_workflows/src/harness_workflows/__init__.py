"""harness_workflows: NAT workflow packages.

Two new in this rewrite:
    - live_replanner: fast 2-5 Hz, emits small ctl.plan.amend patches.
    - experiment_rewriter: slow trigger-driven loop that captures a
      window of bus traffic, runs OE, evaluates, and routes proposals
      through harness_registry's promotion gate.

Six ports of existing /home/jetson1/agents/*:
    - planner (was high-planner)
    - postmortem (was high-postmortem, now parallel_executor)
    - corrector (was mid-corrector, now a subagent of experiment_rewriter)
    - skill_author (was high-skill-author)
    - skill_tester (was mid-skill-tester)
    - narrator (was /home/jetson1/skills/narrator)
"""

__version__ = "0.2.0"
