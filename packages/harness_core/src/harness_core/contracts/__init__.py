"""Wire-level contracts.

The YAMLs / JSON schemas under repo-root `contracts/` are the on-disk
source of truth (external skills/agents/ROS read them directly). Each
module here ports one artifact to a Pydantic model + a loader that
parses the original file. Round-trip tests in
`packages/harness_core/tests/` prove byte-level wire fidelity.

All Phase 1b ports landed:
    - log_entry.LogEntry              <- contracts/log_entry.schema.json
    - episode_message.EpisodeMessage  <- contracts/episode_message.schema.json
    - channels.ChannelRegistry        <- contracts/channels.yaml
    - routes.RouteRegistry            <- contracts/routes.yaml
    - events.EventRegistry            <- contracts/events.yaml
    - policy.PolicyDefaults           <- contracts/policy.defaults.yaml
    - interrupts.InterruptLevels      <- contracts/interrupt_levels.yaml
    - plan.PlanRequest                <- contracts/plan_request.schema.json
    - plan.PlanResponse               <- contracts/plan_response.schema.json
    - skill.SkillVersion              <- contracts/skill_version.schema.json
    - bt.BTRoot                       <- contracts/bt.schema.json
    - hf_eval.HFEvalManifest          <- contracts/hf_eval_manifest.schema.json

Pending (Phase 2-3):
    - contracts/timeouts.yaml
    - contracts/llm_budgets.yaml
    - contracts/promotion.yaml
"""

from harness_core.contracts.bt import BTNode, BTRoot
from harness_core.contracts.channels import (
    Channel,
    ChannelRegistry,
    load_channels,
)
from harness_core.contracts.episode_message import EpisodeMessage
from harness_core.contracts.events import (
    EventRegistry,
    EventShape,
    load_events,
)
from harness_core.contracts.hf_eval import HFEvalManifest, LessonsRecord
from harness_core.contracts.interrupts import (
    InterruptLevel,
    InterruptLevels,
    load_interrupts,
)
from harness_core.contracts.log_entry import LogEntry
from harness_core.contracts.plan import (
    PlanRequest,
    PlanResponse,
    PlanTrial,
)
from harness_core.contracts.policy import PolicyDefaults, load_policy
from harness_core.contracts.routes import (
    Route,
    RouteRegistry,
    Target,
    load_routes,
)
from harness_core.contracts.skill import SkillVersion

__all__ = [
    "Channel",
    "ChannelRegistry",
    "BTNode",
    "BTRoot",
    "EpisodeMessage",
    "EventRegistry",
    "EventShape",
    "InterruptLevel",
    "InterruptLevels",
    "HFEvalManifest",
    "LessonsRecord",
    "LogEntry",
    "PlanRequest",
    "PlanResponse",
    "PlanTrial",
    "PolicyDefaults",
    "Route",
    "RouteRegistry",
    "SkillVersion",
    "Target",
    "load_channels",
    "load_events",
    "load_interrupts",
    "load_policy",
    "load_routes",
]
