"""Streaming post-trial consolidator (§37.6).

`Consolidator.consolidate(run_dir)` assembles a TrialDossier from
``<run_dir>/trials/<trial_id>/trial.json`` (+ optional episode .h5) and asks
Claude to emit ``summary.md`` / ``proposal.md`` / ``proposal.diff`` via
streaming tool calls. Each artifact is written to disk as soon as its
``content_block_stop`` event arrives, so partial output is preserved if the
caller cancels mid-stream.
"""

from __future__ import annotations

import json
import os
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from harness_control.config import settings
from harness_control.errors import LLMError
from harness_control.schemas import TrialResult

from .planner_claude import _resolve_api_key, _safe_close, _tool_use_input
from .prompts import consolidator_v1


# Tool definition for the consolidator. One tool call writes one artifact.
WRITE_ARTIFACT_TOOL: dict[str, Any] = {
    "name": "write_artifact",
    "description": (
        "Write one consolidation artifact to disk. The harness writes each "
        "artifact the moment the call closes — order them: summary, "
        "proposal, diff."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "filename": {
                "type": "string",
                "enum": ["summary.md", "proposal.md", "proposal.diff"],
            },
            "content": {"type": "string"},
        },
        "required": ["filename", "content"],
    },
}


_ALLOWED_ARTIFACTS = {"summary.md", "proposal.md", "proposal.diff"}
_DEFAULT_SUCCESS_THRESHOLD = 0.6


@dataclass
class TrialDossier:
    """In-memory aggregate of a finished experiment's trials."""

    exp_id: str
    skill: str
    baseline_version: str
    intent: str
    trials: list[TrialResult] = field(default_factory=list)
    n_trials: int = 0
    n_success: int = 0

    @property
    def success_rate(self) -> float:
        """Fraction of trials whose outcome is "success" (0.0 when empty)."""
        if self.n_trials == 0:
            return 0.0
        return self.n_success / self.n_trials

    def trials_summary(self) -> list[dict[str, Any]]:
        """Compact per-trial dicts suitable for the user-prompt rows."""
        return [
            {
                "trial_id": t.trial_id,
                "outcome": t.outcome,
                "duration_s": t.duration_s,
            }
            for t in self.trials
        ]


@dataclass
class ConsolidationResult:
    """Outcome of one consolidation run."""

    out_dir: Path
    artifacts: dict[str, Path]
    success_rate: float
    n_trials: int
    n_success: int
    publishable: bool
    threshold: float


class Consolidator:
    """Streams summary/proposal/diff artifacts from Claude into ``out_dir``."""

    def __init__(
        self,
        *,
        model: str | None = None,
        max_tokens: int = 8192,
        client: Any | None = None,
        api_key: str | None = None,
        out_subdir: str = "consolidation",
    ) -> None:
        """Resolve model + client; defer SDK import to first call."""
        try:
            cfg = settings()
            self.model = model or cfg.claude_consolidator_model
        except Exception:
            self.model = model or "claude-opus-4-7"
        self.max_tokens = int(max_tokens)
        self._client = client
        self._api_key = api_key
        self.out_subdir = out_subdir

    # ------------------------------------------------------------------
    # public surface
    # ------------------------------------------------------------------

    def consolidate(
        self,
        run_dir: str | os.PathLike[str],
        *,
        cancel_event: threading.Event | None = None,
        client: Any | None = None,
    ) -> ConsolidationResult:
        """Read run_dir, call Claude streaming, write artifacts; return result."""
        run_path = Path(run_dir)
        dossier = self._load_dossier(run_path)
        out_dir = run_path / self.out_subdir
        out_dir.mkdir(parents=True, exist_ok=True)

        artifacts = self._stream_artifacts(
            dossier=dossier,
            out_dir=out_dir,
            cancel_event=cancel_event or threading.Event(),
            client=client or self._client,
        )

        threshold = self._success_threshold()
        return ConsolidationResult(
            out_dir=out_dir,
            artifacts=artifacts,
            success_rate=dossier.success_rate,
            n_trials=dossier.n_trials,
            n_success=dossier.n_success,
            publishable=dossier.success_rate >= threshold,
            threshold=threshold,
        )

    # ------------------------------------------------------------------
    # dossier assembly
    # ------------------------------------------------------------------

    def _load_dossier(self, run_dir: Path) -> TrialDossier:
        """Walk ``run_dir/trials/<id>/trial.json`` and build a TrialDossier."""
        trials_dir = run_dir / "trials"
        meta = self._load_meta(run_dir)
        trials: list[TrialResult] = []
        if trials_dir.is_dir():
            for path in sorted(trials_dir.glob("*/trial.json")):
                try:
                    raw = json.loads(path.read_text())
                except json.JSONDecodeError:
                    continue
                try:
                    trials.append(TrialResult.model_validate(raw))
                except Exception:
                    # Lenient: skip a malformed row rather than aborting the
                    # whole consolidation — the dossier surfaces a count.
                    continue
        n = len(trials)
        n_ok = sum(1 for t in trials if t.outcome == "success")
        return TrialDossier(
            exp_id=str(meta.get("exp_id") or run_dir.name),
            skill=str(meta.get("skill") or "unknown"),
            baseline_version=str(meta.get("baseline_skill_version") or "HEAD"),
            intent=str(meta.get("intent") or ""),
            trials=trials,
            n_trials=n,
            n_success=n_ok,
        )

    @staticmethod
    def _load_meta(run_dir: Path) -> dict[str, Any]:
        """Return run_dir/meta.json if present, else an empty dict."""
        for name in ("meta.json", "plan.json", "experiment.json"):
            path = run_dir / name
            if path.is_file():
                try:
                    return json.loads(path.read_text())
                except json.JSONDecodeError:
                    continue
        return {}

    # ------------------------------------------------------------------
    # streaming
    # ------------------------------------------------------------------

    def _stream_artifacts(
        self,
        *,
        dossier: TrialDossier,
        out_dir: Path,
        cancel_event: threading.Event,
        client: Any | None,
    ) -> dict[str, Path]:
        """Drive the Claude stream and write each artifact as it closes."""
        if client is None:
            client = self._build_client()

        user_prompt = consolidator_v1.user(
            exp_id=dossier.exp_id,
            skill=dossier.skill,
            baseline_version=dossier.baseline_version,
            intent=dossier.intent,
            success_rate=dossier.success_rate,
            n_trials=dossier.n_trials,
            n_success=dossier.n_success,
            trials_summary=dossier.trials_summary(),
        )

        written: dict[str, Path] = {}
        with client.messages.stream(
            model=self.model,
            max_tokens=self.max_tokens,
            system=[
                {
                    "type": "text",
                    "text": consolidator_v1.SYSTEM,
                    "cache_control": {"type": "ephemeral"},
                }
            ],
            messages=[{"role": "user", "content": user_prompt}],
            tools=[WRITE_ARTIFACT_TOOL],
        ) as stream:
            for event in stream:
                if cancel_event.is_set():
                    _safe_close(stream)
                    break
                artifact = _artifact_from_event(event)
                if artifact is None:
                    continue
                filename, content = artifact
                path = out_dir / filename
                path.write_text(content)
                written[filename] = path
        return written

    def _build_client(self) -> Any:
        """Construct an anthropic.Anthropic client; raise LLMError without a key."""
        try:
            from anthropic import Anthropic  # noqa: PLC0415 — lazy import
        except ImportError as exc:
            raise LLMError(f"anthropic SDK not installed: {exc}") from exc
        key = self._api_key or _resolve_api_key()
        return Anthropic(api_key=key)

    @staticmethod
    def _success_threshold() -> float:
        """Resolve the publishable threshold from settings (or default)."""
        try:
            cfg = settings()
        except Exception:
            return _DEFAULT_SUCCESS_THRESHOLD
        return float(getattr(cfg, "experiment_success_threshold", _DEFAULT_SUCCESS_THRESHOLD))


def _artifact_from_event(event: Any) -> tuple[str, str] | None:
    """Materialize (filename, content) from a finished write_artifact call."""
    raw = _tool_use_input(event, "write_artifact")
    if raw is None:
        return None
    filename = raw.get("filename")
    content = raw.get("content")
    if filename not in _ALLOWED_ARTIFACTS or not isinstance(content, str):
        return None
    return filename, content
