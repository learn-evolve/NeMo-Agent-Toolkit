"""Post-trial analysis (port of /home/jetson1/agents/high-postmortem).

Phase 2 implements as NAT parallel_executor with three sub-analyzers:
    trajectory_summarizer || failure_analyzer || skill_proposer
Always emits evt.postmortem.complete (the per-attempt BT tree
bus_waits on this channel).
"""
