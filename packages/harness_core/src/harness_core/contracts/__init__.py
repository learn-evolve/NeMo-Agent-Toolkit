"""Wire-level contracts.

The legacy contracts under _legacy/contracts/{*.schema.json,*.yaml}
remain authoritative on disk until they are progressively replaced.
Each module here ports one legacy artifact to Pydantic + a loader that
parses the original file, so round-trip tests can prove wire fidelity
during the migration.

Currently ported:
    - log_entry.LogEntry         <- log_entry.schema.json
    - episode_message.EpisodeMessage <- episode_message.schema.json
    - channels.ChannelRegistry   <- channels.yaml

Pending (Phase 1 follow-ups):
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
