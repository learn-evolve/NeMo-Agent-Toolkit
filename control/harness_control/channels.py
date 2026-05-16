"""Canonical channel-name constants. Every redis/mqtt topic in planning.md lives here.

Naming: `<class>.<subject>[.<qualifier>]`. All lowercase, dot-separated.
Glob-style `*` is permitted inside the *_ALL pattern sets at the bottom.
"""

from __future__ import annotations

# -- §5.2 Observations --------------------------------------------------------
OBS_PROPRIO = "obs.proprio"
OBS_IMAGE_CAM_1 = "obs.image.cam_1"
OBS_IMAGE_CAM_2 = "obs.image.cam_2"
OBS_SEMANTIC = "obs.semantic"
OBS_READY = "obs.ready"

# -- §5.2 Actions -------------------------------------------------------------
ACT_CMD = "act.cmd"
ACT_CHUNK = "act.chunk"
ACT_REPLAN_HINT = "act.replan_hint"

# -- §5.2 Control / trial-lifecycle ------------------------------------------
CTL_TRIAL_START = "ctl.trial.start"
CTL_TRIAL_GO = "ctl.trial.go"
CTL_TRIAL_STOP = "ctl.trial.stop"
CTL_TRIAL_RESULT = "ctl.trial.result"
CTL_RESET_REQUEST = "ctl.reset.request"

# -- §28.2 Plan-amendment flow -----------------------------------------------
CTL_PLAN_AMEND = "ctl.plan.amend"
CTL_PLAN_APPLIED = "ctl.plan.applied"
CTL_PLAN_REJECTED = "ctl.plan.rejected"
CTL_PLAN_CURRENT = "ctl.plan.current"

# -- §32.1 Log + event names -------------------------------------------------
EVT_LOG = "evt.log"
EVT_ANNOTATE = "evt.annotate"

# Dotted event-name constants (§32.1). These are LogEntry.event values, not
# channels — but agents grep for them in one place.
EVT_TRIAL_START = "trial.start"
EVT_TRIAL_STOP = "trial.stop"
EVT_TRIAL_SUCCESS = "trial.success"
EVT_PLAN_AMEND_PROPOSED = "plan.amend.proposed"
EVT_PLAN_AMEND_APPLIED = "plan.amend.applied"
EVT_PLAN_AMEND_REJECTED = "plan.amend.rejected"
EVT_CHUNK_ISSUED = "chunk.issued"
EVT_CHUNK_CONSUMED = "chunk.consumed"
EVT_CHUNK_PREEMPTED = "chunk.preempted"
EVT_ACTION_EMITTED = "action.emitted"
EVT_ACTION_CLIPPED = "action.clipped"
EVT_ACTION_ABORTED = "action.aborted"
EVT_SAFETY_WARN = "safety.warn"
EVT_SAFETY_ABORT = "safety.abort"
EVT_CORD_WARN = "cord.warn"
EVT_CORD_ABORT = "cord.abort"
EVT_CORD_RESET = "cord.reset"
EVT_NARRATION_TEXT = "narration.text"
EVT_NARRATION_NUMERIC = "narration.numeric"
EVT_PEER_ROLE = "peer.role"
EVT_PEER_CALIBRATED = "peer.calibrated"
EVT_IPC_MESSAGE = "ipc.message"
EVT_LLM_CALL = "llm.call"
EVT_LLM_LATE = "llm.late"
EVT_LLM_INVALID = "llm.invalid"
EVT_SFT_PAIR = "sft.pair"
EVT_SFT_ADAPTER_SWAP = "sft.adapter.swap"
EVT_VOICE_SAY = "voice.say"
EVT_VOICE_HEARD = "voice.heard"
EVT_USER_DIRECTIVE = "user.directive"
EVT_DEGRADE_START = "degrade.start"
EVT_DEGRADE_END = "degrade.end"

# -- §35.10 Interrupt log events ---------------------------------------------
EVT_INTERRUPT_FIRED = "interrupt.fired"
EVT_INTERRUPT_PROGRESSED = "interrupt.progressed"
EVT_INTERRUPT_RESOLVED = "interrupt.resolved"
INTERRUPT_REQUEST = "ctl.interrupt.request"
INTERRUPT_STATE = "ctl.interrupt.state"

# -- §25.1 Cross-bot narration / swarm ---------------------------------------
SWARM_NARRATION_TEXT = "swarm.narration.text"
SWARM_NARRATION_NUMERIC = "swarm.narration.numeric"
SWARM_NARRATION_INTENT = "swarm.narration.intent"
SWARM_ROLE_REQUEST = "swarm.role.request"
SWARM_ROLE_GRANTED = "swarm.role.granted"
SWARM_TURN_DONE = "swarm.turn.done"
SWARM_TURN_REQUEST = "swarm.turn.request"
SWARM_USER_DIRECTIVE = "swarm.user.directive"
SWARM_PREVIEW_CAM_1 = "swarm.preview.cam_1"
SWARM_PROPRIO = "swarm.proprio"

# -- Glob patterns for psubscribe --------------------------------------------
OBS_ALL = "obs.*"
ACT_ALL = "act.*"
CTL_ALL = "ctl.*"
EVT_ALL = "evt.*"
SWARM_ALL = "swarm.*"
INTERRUPT_ALL = "ctl.interrupt.*"

# Aliases requested by Phase-1 work agents. The EVT_ prefix in this module marks
# "event class" topics per §32.1; downstream code often uses the un-prefixed
# name. Both refer to the same channel string.
CORD_WARN = EVT_CORD_WARN
CORD_ABORT = EVT_CORD_ABORT
CORD_RESET = EVT_CORD_RESET
INTERRUPT_FIRED = EVT_INTERRUPT_FIRED
INTERRUPT_PROGRESSED = EVT_INTERRUPT_PROGRESSED
INTERRUPT_RESOLVED = EVT_INTERRUPT_RESOLVED
OBS_IMAGE_PREFIX = "obs.image"  # namespace; .cam_N appended at publish time

# Additional swarm aliases used by innate-os/agents/role_agent.py
SWARM_ROLE_ACCEPT = SWARM_ROLE_GRANTED              # alias — same channel
SWARM_TURN_START = "swarm.turn.start"               # peer "your turn" signal
