"""Embedded log-stream function group.

The canonical 9-file trial directory writer (episode.h5 + 8 JSONL
sidecars) lives here as a NAT function group. The existing
/home/jetson1/skills/log-stream/ skill remains the on-the-wire
subscriber until Phase 2 cuts traffic over to the bridge-mounted
in-process version of this module.
"""
