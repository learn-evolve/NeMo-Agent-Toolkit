"""Wire-level contracts.

The YAMLs / JSON schemas under repo-root `contracts/` are the on-disk
source of truth (external skills/agents/ROS read them directly). Each
module here ports one artifact to a Pydantic model + a loader that
parses the original file. Round-trip tests in
`packages/harness_core/tests/` prove byte-level wire fidelity.

Currently ported:
    - log_entry.LogEntry         <- contracts/log_entry.schema.json
    - episode_message.EpisodeMessage <- contracts/episode_message.schema.json
    - channels.ChannelRegistry   <- contracts/channels.yaml

Pending (Phase 1b follow-ups):
    - routes, events, policy_defaults, interrupt_levels,
      plan_request/response, skill_version, hf_eval_manifest, bt schema
    - new contracts/timeouts.yaml, contracts/llm_budgets.yaml,
      contracts/promotion.yaml (Phases 2-3)
"""

from harness_core.contracts.channels import (
    Channel,
    ChannelRegistry,
    load_channels,
)
from harness_core.contracts.episode_message import EpisodeMessage
from harness_core.contracts.log_entry import LogEntry

__all__ = [
    "Channel",
    "ChannelRegistry",
    "EpisodeMessage",
    "LogEntry",
    "load_channels",
]
