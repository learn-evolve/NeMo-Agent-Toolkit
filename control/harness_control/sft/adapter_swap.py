"""AdapterSwap — manage Ollama Modelfiles + per-skill hot-swap (§17.2 steps 7-8).

Talks to the local Ollama HTTP API (`/api/tags`, `/api/create`) via httpx,
renders Modelfile templates ('FROM <base> / ADAPTER <path>'), and reads/writes
`state/<skill>_active_adapter.json` (the file `LoraPromoter` writes). `swap()`
records the swap into the history, `rollback()` restores the previous active
tag. Network calls are isolated behind a single httpx.Client field so tests
can inject a fake.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

import httpx

from harness_control.errors import HarnessError


MODELFILE_TEMPLATE = "FROM {base}\nADAPTER {adapter_path}\n"


def render_modelfile(base: str, adapter_path: str | os.PathLike[str]) -> str:
    """Render a 2-line Modelfile: FROM <base> + ADAPTER <adapter_path>."""
    if not base:
        raise HarnessError("render_modelfile: base model name is required")
    if not adapter_path:
        raise HarnessError("render_modelfile: adapter_path is required")
    return MODELFILE_TEMPLATE.format(base=base, adapter_path=str(adapter_path))


@dataclass
class SwapResult:
    """Outcome of an `AdapterSwap.swap()` call."""

    skill: str
    tag: str
    previous_tag: Optional[str]
    pointer_path: str
    modelfile_path: Optional[str]


class AdapterSwap:
    """Local-Ollama adapter manager: list / create / swap / rollback per skill."""

    def __init__(
        self,
        *,
        ollama_url: str = "http://127.0.0.1:11434",
        state_dir: str | os.PathLike[str] = "state",
        modelfile_dir: str | os.PathLike[str] | None = None,
        client: httpx.Client | None = None,
        timeout_s: float = 60.0,
    ) -> None:
        """Wire up an httpx.Client + on-disk state dir for adapter management."""
        self.ollama_url = ollama_url.rstrip("/")
        self.state_dir = Path(state_dir)
        self.modelfile_dir = Path(modelfile_dir) if modelfile_dir else self.state_dir / "modelfiles"
        self._owns_client = client is None
        self.client = client or httpx.Client(timeout=timeout_s)
        self.timeout_s = timeout_s

    def close(self) -> None:
        """Close the underlying httpx.Client if we created it."""
        if self._owns_client:
            try:
                self.client.close()
            except Exception:
                pass

    def __enter__(self) -> "AdapterSwap":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    # -- Ollama HTTP -----------------------------------------------------------

    def list_models(self) -> list[dict[str, Any]]:
        """GET /api/tags → list of model dicts. Raises HarnessError on transport fail."""
        url = f"{self.ollama_url}/api/tags"
        try:
            resp = self.client.get(url)
        except httpx.HTTPError as exc:
            raise HarnessError(f"ollama list_models transport: {exc}") from exc
        if resp.status_code != 200:
            raise HarnessError(
                f"ollama list_models {resp.status_code}: {resp.text[:200]}",
            )
        try:
            body = resp.json()
        except json.JSONDecodeError as exc:
            raise HarnessError(f"ollama list_models bad JSON: {exc}") from exc
        if not isinstance(body, dict):
            raise HarnessError("ollama list_models: unexpected shape")
        return list(body.get("models") or [])

    def create_modelfile(
        self,
        base: str,
        adapter_path: str | os.PathLike[str],
        tag: str,
        *,
        write_path: str | os.PathLike[str] | None = None,
    ) -> Path:
        """Render + write a Modelfile for `tag` and POST /api/create to Ollama."""
        if not tag:
            raise HarnessError("create_modelfile: tag is required")
        body = render_modelfile(base, adapter_path)
        out = Path(write_path) if write_path else self.modelfile_dir / f"{tag}.Modelfile"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(body, encoding="utf-8")
        url = f"{self.ollama_url}/api/create"
        payload = {"name": tag, "modelfile": body}
        try:
            resp = self.client.post(url, json=payload)
        except httpx.HTTPError as exc:
            raise HarnessError(f"ollama create transport: {exc}") from exc
        if resp.status_code not in (200, 201):
            raise HarnessError(
                f"ollama create {resp.status_code}: {resp.text[:200]}",
            )
        return out

    # -- swap / rollback -------------------------------------------------------

    def swap(self, skill: str, tag: str) -> SwapResult:
        """Update `state/<skill>_active_adapter.json` to point active_adapter=tag."""
        if not skill:
            raise HarnessError("swap: skill is required")
        if not tag:
            raise HarnessError("swap: tag is required")
        ptr_path = self._pointer_path(skill)
        existing = self._read_pointer(ptr_path)
        previous = existing.get("active_adapter") if existing else None
        history: list[dict[str, Any]] = list(existing.get("history") or []) if existing else []
        if existing is not None and previous is not None and previous != tag:
            history.append({
                "version": int(existing.get("version", 1)),
                "active_adapter": previous,
                "baseline_adapter": existing.get("baseline_adapter"),
                "promoted_at": existing.get("promoted_at") or self._now_iso(),
            })
        new = {
            "skill": skill,
            "active_adapter": tag,
            "baseline_adapter": previous,
            "version": int(existing.get("version", 1)) + 1 if existing else 1,
            "promoted_at": self._now_iso(),
            "history": history[-3:],
        }
        self._write_pointer(ptr_path, new)
        return SwapResult(
            skill=skill, tag=tag, previous_tag=previous,
            pointer_path=str(ptr_path),
            modelfile_path=str(self.modelfile_dir / f"{tag}.Modelfile"),
        )

    def rollback(self, skill: str) -> SwapResult:
        """Restore the most recent history entry as the active adapter."""
        if not skill:
            raise HarnessError("rollback: skill is required")
        ptr_path = self._pointer_path(skill)
        existing = self._read_pointer(ptr_path)
        if existing is None:
            raise HarnessError(f"rollback: no pointer for skill={skill}")
        history: list[dict[str, Any]] = list(existing.get("history") or [])
        if not history:
            raise HarnessError(f"rollback: history empty for skill={skill}")
        prev = history.pop()
        prev_tag = str(prev.get("active_adapter") or "")
        if not prev_tag:
            raise HarnessError(f"rollback: history entry missing tag for {skill}")
        # The current active goes back into history (so a redo is possible).
        current_tag = existing.get("active_adapter")
        new_history = list(history)
        if current_tag and current_tag != prev_tag:
            new_history.append({
                "version": int(existing.get("version", 1)),
                "active_adapter": current_tag,
                "baseline_adapter": existing.get("baseline_adapter"),
                "promoted_at": existing.get("promoted_at") or self._now_iso(),
                "rolled_back_from": True,
            })
        new = {
            "skill": skill,
            "active_adapter": prev_tag,
            "baseline_adapter": prev.get("baseline_adapter"),
            "version": int(prev.get("version", existing.get("version", 1))),
            "promoted_at": self._now_iso(),
            "history": new_history[-3:],
        }
        self._write_pointer(ptr_path, new)
        return SwapResult(
            skill=skill, tag=prev_tag, previous_tag=current_tag,
            pointer_path=str(ptr_path),
            modelfile_path=str(self.modelfile_dir / f"{prev_tag}.Modelfile"),
        )

    # -- pointer io ------------------------------------------------------------

    def _pointer_path(self, skill: str) -> Path:
        """Location of `state/<skill>_active_adapter.json` (matches LoraPromoter)."""
        return self.state_dir / f"{skill}_active_adapter.json"

    def _read_pointer(self, path: Path) -> dict[str, Any] | None:
        """Read the pointer file or return None if absent. Raises on bad JSON."""
        if not path.is_file():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise HarnessError(f"pointer {path} is not valid JSON: {exc}") from exc

    def _write_pointer(self, path: Path, data: dict[str, Any]) -> None:
        """Write the pointer JSON (parents created, pretty-printed, sorted keys)."""
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")

    @staticmethod
    def _now_iso() -> str:
        """ISO-8601 UTC timestamp."""
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


__all__ = ["AdapterSwap", "MODELFILE_TEMPLATE", "SwapResult", "render_modelfile"]
