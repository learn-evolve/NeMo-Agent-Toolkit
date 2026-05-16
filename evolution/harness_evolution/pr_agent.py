"""Open a PR via `gh` CLI, or fall back to a `.pr-pending.md` next to the eval.

PR title format (§9.4): `[skill:<name>] <exp_id> +Δpp (n=<eval>)`.
Body bundles summary.md + an eval link.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict

from harness_control.errors import HarnessError

logger = logging.getLogger(__name__)


@dataclass
class PRResult:
    """Outcome of PRAgent.open_pr (gh path or fallback)."""

    opened: bool
    title: str
    body_path: str
    url: str | None = None
    reason: str = ""


class _EvalSnapshot(BaseModel):
    """Tolerant view of the eval.json we read for PR-title computation."""

    model_config = ConfigDict(extra="allow")
    skill: str | None = None
    branch: str | None = None
    exp_id: str | None = None
    n_trials: int | None = None
    success_rate: float | None = None


def _delta_pp(eval_snapshot: _EvalSnapshot, baseline_rate: float | None) -> float:
    """Return percentage-points delta if a baseline rate is known, else NaN."""
    if eval_snapshot.success_rate is None or baseline_rate is None:
        return float("nan")
    return (eval_snapshot.success_rate - baseline_rate) * 100.0


def _format_delta(delta: float) -> str:
    """Render '+Δpp' or '?pp' for the PR title."""
    if delta != delta:  # NaN
        return "?pp"
    sign = "+" if delta >= 0 else ""
    return f"{sign}{delta:.1f}pp"


def build_pr_title(eval_path: str | os.PathLike[str], baseline_rate: float | None = None,
                   *, skill_override: str | None = None,
                   exp_id_override: str | None = None) -> str:
    """Compute `[skill:<name>] <exp_id> +Δpp (n=<eval>)` from an eval.json."""
    snap = _load_eval(eval_path)
    skill = skill_override or snap.skill or "unknown"
    exp_id = exp_id_override or snap.exp_id or (snap.branch or "exp-unknown").split("/")[-1]
    n_eval = snap.n_trials if snap.n_trials is not None else 0
    delta = _format_delta(_delta_pp(snap, baseline_rate))
    return f"[skill:{skill}] {exp_id} {delta} (n={n_eval})"


def build_pr_body(summary_md: str | os.PathLike[str], eval_path: str | os.PathLike[str],
                  *, wandb_url: str | None = None, hf_url: str | None = None,
                  dropped: list[str] | None = None) -> str:
    """Compose the PR body: summary.md text + an eval link + bullets (§9.4)."""
    s = Path(summary_md)
    e = Path(eval_path)
    summary_text = s.read_text() if s.is_file() else f"_summary.md missing at {s}_"
    rel_eval = str(e)
    parts: list[str] = [summary_text.rstrip(), "", "## Eval", f"- eval.json: `{rel_eval}`"]
    if wandb_url:
        parts.append(f"- W&B run: {wandb_url}")
    if hf_url:
        parts.append(f"- HF dataset: {hf_url}")
    if dropped:
        parts.append("\n## Dropped episodes")
        for d in dropped:
            parts.append(f"- {d}")
    return "\n".join(parts) + "\n"


def _load_eval(path: str | os.PathLike[str]) -> _EvalSnapshot:
    """Read eval.json into a tolerant pydantic snapshot."""
    p = Path(path)
    if not p.is_file():
        raise HarnessError(f"eval.json not found: {p}")
    try:
        data: Any = json.loads(p.read_text())
    except json.JSONDecodeError as exc:
        raise HarnessError(f"eval.json is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise HarnessError(f"eval.json is not an object: {p}")
    return _EvalSnapshot(**data)


class PRAgent:
    """Open a PR via gh, else write `.pr-pending.md` next to the eval."""

    def __init__(self, *, gh_bin: str | None = None,
                 runner: Any = None) -> None:
        """gh_bin defaults to shutil.which('gh'); runner overridable for tests."""
        self.gh_bin = gh_bin if gh_bin is not None else shutil.which("gh") or ""
        self._runner = runner or subprocess.run

    def open_pr(
        self,
        branch: str,
        summary_md: str | os.PathLike[str],
        eval_json: str | os.PathLike[str],
        *,
        base_branch: str = "main",
        baseline_rate: float | None = None,
        wandb_url: str | None = None,
        hf_url: str | None = None,
        dropped: list[str] | None = None,
    ) -> PRResult:
        """Open a PR; fall back to writing `.pr-pending.md` if gh missing."""
        title = build_pr_title(eval_json, baseline_rate)
        body = build_pr_body(
            summary_md, eval_json,
            wandb_url=wandb_url, hf_url=hf_url, dropped=dropped,
        )
        if not self.gh_bin:
            return self._fallback(eval_json, title, body, "gh not installed")
        cmd = [
            self.gh_bin, "pr", "create",
            "--head", branch,
            "--base", base_branch,
            "--title", title,
            "--body", body,
        ]
        try:
            res = self._runner(
                cmd, capture_output=True, text=True, check=False,
            )
        except OSError as exc:
            return self._fallback(eval_json, title, body, f"gh execution failed: {exc}")
        if getattr(res, "returncode", 1) != 0:
            stderr = getattr(res, "stderr", "") or ""
            return self._fallback(
                eval_json, title, body,
                f"gh exited {res.returncode}: {stderr.strip()}",
            )
        url = (getattr(res, "stdout", "") or "").strip().splitlines()
        return PRResult(
            opened=True, title=title,
            body_path=str(Path(eval_json).with_name("pr-body.md")),
            url=url[-1] if url else None,
            reason="gh ok",
        )

    @staticmethod
    def _fallback(
        eval_json: str | os.PathLike[str], title: str, body: str, reason: str,
    ) -> PRResult:
        """Write a `.pr-pending.md` next to the eval and return its path."""
        out = Path(eval_json).with_name(".pr-pending.md")
        text = f"# {title}\n\n_pending: {reason}_\n\n{body}"
        out.write_text(text)
        logger.warning("PRAgent fallback (%s) → %s", reason, out)
        return PRResult(
            opened=False, title=title, body_path=str(out), url=None, reason=reason,
        )


__all__ = ["PRAgent", "PRResult", "build_pr_body", "build_pr_title"]
