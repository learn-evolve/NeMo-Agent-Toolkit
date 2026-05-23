"""
evaluator.py — rubric scorer for the task_prompt_refine OE project.

The seed document is a structured plan derived from a raw verbal prompt.
We score four dimensions:

  sections    — all required headings present (## Raw prompt, ## Refined goal,
                ## Subgoals, ## Success criteria, ## Likely failure modes,
                ## Tool plan)
  tools       — at least one mention of a real tool from the harness
                vocabulary AND no mentions of fictional/hallucinated tools
                under the "## Tool plan" section
  length      — total characters in [200, 3000] (planner-consumable)
  no_placeholders — no remaining angle-bracket <placeholders>

combined_score is the simple mean of the four dimensions. Hard zero if
the placeholder check fails (an unfilled template is useless downstream).
"""
from __future__ import annotations

import re
from pathlib import Path


REQUIRED_SECTIONS = (
    "## Raw prompt",
    "## Refined goal",
    "## Subgoals",
    "## Success criteria",
    "## Likely failure modes",
    "## Tool plan",
)

# Real tools/services in the harness that the refined plan may reference.
# Matched case-insensitively against substrings of the document.
VALID_TOOLS = (
    "arm_move_to_xyz",
    "base_explore",
    "sampling_controller",
    "inspect_scene",
    "observe",
    "reset",
    "task_supervisor",
    "brain_harness_bridge",
    "perception_bridge",
    "seg_localize_track_node",
)

# Placeholder pattern: <something> that isn't an HTML/MD-safe sentinel.
# We're lenient on `<br>` / `</...>` etc; the concern is leftover prose like
# <fill in> or <target object>. Any angle-bracket token that contains a space
# or has no slash and looks like English counts as a placeholder.
_PLACEHOLDER_RE = re.compile(r"<[A-Za-z][^>\n]{2,}>")


def _read(path: str) -> str:
    return Path(path).read_text(encoding="utf-8", errors="replace")


def _strip_html_comments(text: str) -> str:
    """Header comments are guidance for OE, not part of the rendered plan;
    exclude them from rubric scoring so the seed file scores fairly."""
    return re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)


def _section_score(text: str) -> float:
    hit = sum(1 for s in REQUIRED_SECTIONS if s in text)
    return hit / len(REQUIRED_SECTIONS)


def _tools_score(text: str) -> float:
    """Reward presence of real tools; penalize obvious fictional tool calls.

    The "## Tool plan" section is the strict zone: every bulleted step there
    should mention at least one real tool. We approximate this by counting
    bullets vs. bullets-that-mention-a-real-tool.
    """
    lowered = text.lower()
    real_mentions = sum(1 for t in VALID_TOOLS if t.lower() in lowered)
    if real_mentions == 0:
        return 0.0

    # Extract the "## Tool plan" section body.
    m = re.search(r"##\s*Tool plan\s*\n(.*?)(?:\n##\s|\Z)", text, flags=re.DOTALL)
    if not m:
        # Section missing — sections_score already penalizes; give partial credit.
        return min(1.0, real_mentions / 3.0)
    body = m.group(1)
    bullets = [ln for ln in body.splitlines()
               if re.match(r"^\s*([-*]|\d+\.)\s+\S", ln)]
    if not bullets:
        return min(1.0, real_mentions / 3.0)
    tool_set_lower = tuple(t.lower() for t in VALID_TOOLS)
    bullets_with_tool = sum(
        1 for b in bullets if any(t in b.lower() for t in tool_set_lower)
    )
    ratio = bullets_with_tool / len(bullets)
    # Blend: vocabulary coverage + per-bullet discipline.
    coverage = min(1.0, real_mentions / len(VALID_TOOLS) * 3.0)
    return 0.5 * coverage + 0.5 * ratio


def _length_score(text: str) -> float:
    n = len(text)
    lo, hi = 200, 3000
    if n < lo:
        return max(0.0, n / lo)
    if n > hi:
        # Linearly decay past hi; zero at 2*hi.
        return max(0.0, 1.0 - (n - hi) / hi)
    # Inside window: full marks (compact OR thorough are both fine).
    return 1.0


def _no_placeholders_score(text: str) -> float:
    leftover = _PLACEHOLDER_RE.findall(text)
    return 0.0 if leftover else 1.0


def evaluate(program_path: str) -> dict:
    raw = _read(program_path)
    # Sections check looks at the full document (raw header comments can't
    # supply REQUIRED_SECTIONS because those are level-2 headings).
    scored = _strip_html_comments(raw)

    metrics = {
        "sections":        _section_score(scored),
        "tools":           _tools_score(scored),
        "length":          _length_score(scored),
        "no_placeholders": _no_placeholders_score(scored),
    }
    if metrics["no_placeholders"] == 0.0:
        # Unfilled template is unusable downstream — hard zero.
        metrics["combined_score"] = 0.0
    else:
        vals = list(metrics.values())
        metrics["combined_score"] = sum(vals) / len(vals)
    return metrics


if __name__ == "__main__":
    import json
    import sys
    print(json.dumps(evaluate(sys.argv[1]), indent=2))
