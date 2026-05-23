"""Skill tester (port of /home/jetson1/agents/mid-skill-tester).

Phase 2 wraps as a NAT workflow that scores a candidate skill /
tree against eval/scenarios.yaml. Score is written to the
rewrite registry; promotion gate consumes it.
"""
