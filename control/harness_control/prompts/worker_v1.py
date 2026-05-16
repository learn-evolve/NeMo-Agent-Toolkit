"""Worker executor prompt v1 (planning §26.1).

Enumerated, token-bounded. SYSTEM + SKILL block stay stable across many ticks
so they cache well; OBS/PEER varies tick-to-tick.
"""

from __future__ import annotations

from typing import Any, Iterable

from harness_control.schemas import Action, NarrationEvent, ObservationFrame, Plan

PROMPT_VERSION = "worker.v1"

_SYSTEM = (
    "You are the fast-loop executor for bot {bot_id}.\n"
    "Each tick you receive: PLAN (what the skill intends), OBS (what you sense),\n"
    "and optionally PEER (what your peer told you). You output one ACTION as JSON.\n"
    "\n"
    "Rules:\n"
    "1. If OBS.violations is non-empty OR PEER.urgency == \"abort\", "
    "output kind=\"safety_retreat\".\n"
    "2. If PEER is present with confidence >= 0.5 and urgency in {{\"correct\"}}, "
    "blend its delta into PLAN.next.\n"
    "3. Otherwise, output PLAN.next as-is.\n"
    "4. Always include a one-sentence rationale.\n"
    "5. Output JSON only. Schema: "
    "{{ kind: \"joint\"|\"cartesian\"|\"twist\"|\"primitive\"|\"safety_retreat\",\n"
    "   vec: [...], primitive: null|{{name,args}}, ttl_ms: int, "
    "rationale: \"<= 20 words\" }}."
)


def _fmt_vec(vec: Iterable[float] | None, n: int = 6) -> str:
    """Render a numeric vector to `n` decimals as a compact list."""
    if vec is None:
        return "[]"
    return "[" + ", ".join(f"{float(v):.{n}f}" for v in vec) + "]"


def _violations(obs: ObservationFrame) -> list[str]:
    """Read violations from `obs.extras.safety.reasons` or `obs.extras.violations`."""
    extras = obs.extras or {}
    safety = extras.get("safety")
    if isinstance(safety, dict):
        reasons = safety.get("reasons")
        if isinstance(reasons, list):
            return [str(r) for r in reasons]
    vio = extras.get("violations")
    if isinstance(vio, list):
        return [str(v) for v in vio]
    return []


def _semantic_summary(obs: ObservationFrame) -> str:
    """Return a compact one-line semantic summary, or 'n/a'."""
    sem = obs.semantic
    if not sem:
        return "n/a"
    if isinstance(sem, dict):
        if "summary" in sem and sem["summary"]:
            return str(sem["summary"])
        # Best-effort compact rendering
        keys = sorted(sem.keys())[:4]
        return ", ".join(f"{k}={sem[k]}" for k in keys) or "n/a"
    return str(sem)


def _peer_block(peer: NarrationEvent | None, current_seq: int) -> str:
    """Render the PEER section, or empty string when no peer narration."""
    if peer is None:
        return ""
    age = current_seq - (peer.trace.watcher_obs_seq or current_seq)
    refs = []
    for r in peer.references or []:
        bit = f"{r.kind}"
        if r.id:
            bit += f":{r.id}"
        if r.reason:
            bit += f" ({r.reason})"
        refs.append(bit)
    refs_summary = "; ".join(refs) if refs else "none"
    corr = peer.corrections
    return (
        "PEER:\n"
        f"  urgency:      {peer.urgency}\n"
        f"  conf:         {peer.confidence:.2f}\n"
        f"  said:         {peer.narration}\n"
        f"  corrections:  {corr.model_dump(exclude_none=True)}\n"
        f"  refs_summary: {refs_summary}\n"
        f"  age_seqs:     {age}\n"
    )


def _history_block(history: list[Action] | None) -> str:
    """Render the last-3 action history block."""
    if not history:
        return "HISTORY: (none)\n"
    last3 = list(history)[-3:]
    lines = ["HISTORY:"]
    for a in last3:
        lines.append(f"  - {a.kind} {_fmt_vec(a.vec)}")
    return "\n".join(lines) + "\n"


def _next_waypoint(plan: Plan) -> str:
    """Return the next-waypoint vector string, or '[]' if none."""
    if plan.waypoints:
        return _fmt_vec(plan.waypoints[0])
    return "[]"


def render(
    *,
    skill: str,
    skill_version: str,
    plan: Plan,
    obs: ObservationFrame,
    peer: NarrationEvent | None = None,
    history: list[Action] | None = None,
    bot_id: str = "maurice-01",
    ee_pose: list[float] | None = None,
) -> str:
    """Render the worker prompt body (planning §26.1).

    SYSTEM + SKILL + history form the cache-stable prefix; OBS and PEER vary.
    """
    system = _SYSTEM.format(bot_id=bot_id)
    user = (
        f"SKILL:     {skill}@{skill_version}\n"
        f"PLAN:\n"
        f"  phase:        {plan.phase}\n"
        f"  next:         {_next_waypoint(plan)}\n"
        f"  success_pred: {plan.success_predicate}\n"
        f"OBS:\n"
        f"  seq:          {obs.seq}\n"
        f"  qpos:         {_fmt_vec(obs.proprio.qpos)}\n"
        f"  qvel:         {_fmt_vec(obs.proprio.qvel)}\n"
        f"  ee_pose:      {_fmt_vec(ee_pose)}\n"
        f"  semantic:     {_semantic_summary(obs)}\n"
        f"  violations:   {_violations(obs) or []}\n"
    )
    user += _peer_block(peer, obs.seq)
    user += _history_block(history)
    return f"SYSTEM:\n{system}\n\nUSER:\n{user}"


__all__ = ["render", "PROMPT_VERSION"]
