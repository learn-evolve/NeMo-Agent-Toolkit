"""Claude prompt template that turns a summary.md + eval.json into a PR title + body.

This module exposes (a) a `build_messages(...)` helper that returns the
anthropic-SDK-shaped message list and (b) a thin streaming runner. The agent
keeps the SDK call optional: if `anthropic` is not installed the renderer still
works for unit tests of message construction.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Iterator

SYSTEM_PROMPT = (
    "You are the PR-writing agent for the learning-harness. "
    "Given an experiment summary.md and an eval.json, produce a pull-request "
    "title and body suitable for human review.\n"
    "Rules:\n"
    "- Title MUST follow `[skill:<name>] <exp_id> +Δpp (n=<eval>)`.\n"
    "- Body MUST keep the summary.md verbatim under a `## Summary` heading,"
    " then a `## Eval` section with success_rate, ci_95, per-failure-kind.\n"
    "- Keep the body under 6000 characters. Markdown only. No code fences "
    "around the whole document."
)

USER_TEMPLATE = (
    "Experiment summary (markdown):\n\n---\n{summary_md}\n---\n\n"
    "Eval JSON:\n```json\n{eval_json}\n```\n\n"
    "Baseline success rate (proportion): {baseline_rate}\n"
    "Return ONLY two sections — a single line beginning with `TITLE: ` and "
    "then the body (no preamble)."
)


def render_user_prompt(
    summary_md: str | os.PathLike[str],
    eval_json: str | os.PathLike[str],
    *,
    baseline_rate: float | None = None,
) -> str:
    """Substitute summary.md + eval.json contents into the user prompt template."""
    summary_text = Path(summary_md).read_text() if Path(summary_md).is_file() else ""
    eval_text = Path(eval_json).read_text() if Path(eval_json).is_file() else "{}"
    try:
        parsed = json.loads(eval_text)
        eval_text = json.dumps(parsed, indent=2, sort_keys=True)
    except json.JSONDecodeError:
        pass
    return USER_TEMPLATE.format(
        summary_md=summary_text.rstrip(),
        eval_json=eval_text,
        baseline_rate="unknown" if baseline_rate is None else f"{baseline_rate:.4f}",
    )


def build_messages(
    summary_md: str | os.PathLike[str],
    eval_json: str | os.PathLike[str],
    *,
    baseline_rate: float | None = None,
) -> list[dict[str, Any]]:
    """Return the anthropic-SDK-shaped messages list (system goes elsewhere)."""
    return [{
        "role": "user",
        "content": render_user_prompt(
            summary_md, eval_json, baseline_rate=baseline_rate,
        ),
    }]


def stream_pr_text(
    summary_md: str | os.PathLike[str],
    eval_json: str | os.PathLike[str],
    *,
    api_key: str,
    model: str = "claude-opus-4-7",
    baseline_rate: float | None = None,
    max_tokens: int = 2048,
) -> Iterator[str]:
    """Stream text deltas from the Anthropic API. Requires `anthropic` installed."""
    try:
        import anthropic
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError(
            "anthropic SDK not installed; install with `pip install anthropic`",
        ) from exc
    client = anthropic.Anthropic(api_key=api_key)
    messages = build_messages(summary_md, eval_json, baseline_rate=baseline_rate)
    with client.messages.stream(
        model=model, system=SYSTEM_PROMPT,
        max_tokens=max_tokens, messages=messages,
    ) as stream:
        for delta in stream.text_stream:
            yield delta


def parse_pr_text(text: str) -> tuple[str, str]:
    """Split a streamed response into (title, body); raises if no TITLE: line."""
    for i, line in enumerate(text.splitlines()):
        stripped = line.lstrip()
        if stripped.upper().startswith("TITLE:"):
            title = stripped.split(":", 1)[1].strip()
            body = "\n".join(text.splitlines()[i + 1:]).lstrip("\n")
            return title, body
    raise ValueError("response missing required 'TITLE: ' line")


__all__ = [
    "SYSTEM_PROMPT", "USER_TEMPLATE",
    "build_messages", "parse_pr_text", "render_user_prompt", "stream_pr_text",
]
