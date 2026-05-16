"""File-IPC Maildir helpers per planning §19.

The harness, the claude CLI, the codex CLI, and the feedback daemon coordinate
by dropping JSON messages into per-agent Maildir-style trees:

    <root>/<box>/{tmp,inbox,processing,done,failed}/<ulid>.json

Where ``<box>`` is one of ``claude``, ``codex``, ``harness``, ``feedback``.
Writes are atomic (``tmp/<ulid>.json`` then rename to ``inbox/<ulid>.json``).
Consumers move messages from ``inbox`` → ``processing`` → ``done``/``failed``
via :func:`mark_processing`, :func:`mark_done`, :func:`mark_failed`. ULID
filenames give natural lexicographic ordering.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from harness_control.errors import IPCError
from harness_control.ids import new_ulid

# Per planning §19.1
VALID_BOXES: tuple[str, ...] = ("claude", "codex", "harness", "feedback")
_SUBDIRS: tuple[str, ...] = ("tmp", "inbox", "outbox", "processing", "done", "failed")
DEFAULT_ROOT: str = os.path.expanduser("~/.learning-harness/ipc")


def _ipc_root(root: str | os.PathLike[str] | None = None) -> Path:
    """Return the IPC root: explicit arg, ``HARNESS_IPC_ROOT`` env, or default."""
    if root is not None:
        return Path(root)
    env = os.environ.get("HARNESS_IPC_ROOT")
    return Path(env) if env else Path(DEFAULT_ROOT)


def _check_box(box: str) -> str:
    """Validate ``box`` is one of the four known agent boxes."""
    if box not in VALID_BOXES:
        raise IPCError(f"unknown ipc box: {box!r} (want one of {VALID_BOXES})")
    return box


def ensure_layout(root: str | os.PathLike[str] | None = None) -> Path:
    """Create the full Maildir tree under ``root`` and return it as a Path."""
    base = _ipc_root(root)
    for box in VALID_BOXES:
        for sub in _SUBDIRS:
            (base / box / sub).mkdir(parents=True, exist_ok=True)
    return base


def _utc_iso() -> str:
    """Return the current UTC instant as a Z-suffixed ISO8601 string."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass(frozen=True)
class Message:
    """A parsed Maildir IPC message and its location on disk."""

    id: str
    to: str
    kind: str
    body: dict[str, Any]
    path: Path
    sender: str = "unknown"
    ts: str = ""
    extras: dict[str, Any] = field(default_factory=dict)

    @property
    def state(self) -> str:
        """Return the lifecycle state inferred from the parent directory name."""
        return self.path.parent.name

    def to_payload(self) -> dict[str, Any]:
        """Serialize this message back to its on-disk JSON shape."""
        payload: dict[str, Any] = {
            "id": self.id,
            "from": self.sender,
            "to": self.to,
            "kind": self.kind,
            "ts": self.ts,
            "body": self.body,
        }
        payload.update(self.extras)
        return payload


def write_message(
    to: str,
    kind: str,
    body: dict[str, Any],
    *,
    sender: str = "unknown",
    root: str | os.PathLike[str] | None = None,
    ulid: str | None = None,
) -> Path:
    """Atomically write a message to ``<root>/<to>/inbox/<ulid>.json``."""
    _check_box(to)
    if not isinstance(kind, str) or not kind:
        raise IPCError("kind must be a non-empty string")
    if not isinstance(body, dict):
        raise IPCError(f"body must be a dict, got {type(body).__name__}")
    base = ensure_layout(root)
    uid = ulid or new_ulid()
    payload = {
        "id": uid,
        "from": sender,
        "to": to,
        "kind": kind,
        "ts": _utc_iso(),
        "body": body,
    }
    tmp_path = base / to / "tmp" / f"{uid}.json"
    final_path = base / to / "inbox" / f"{uid}.json"
    try:
        with open(tmp_path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, sort_keys=True)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, final_path)
    except OSError as exc:
        # Best-effort cleanup of the half-written tmp file.
        try:
            tmp_path.unlink()
        except OSError:
            pass
        raise IPCError(f"write_message failed at {final_path}: {exc}") from exc
    return final_path


def _load_message(path: Path) -> Message:
    """Parse a single JSON file into a :class:`Message`."""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except OSError as exc:
        raise IPCError(f"read failed at {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise IPCError(f"malformed ipc message at {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise IPCError(f"ipc message at {path} is not an object")
    extras = {
        k: v
        for k, v in data.items()
        if k not in ("id", "from", "to", "kind", "ts", "body")
    }
    return Message(
        id=str(data.get("id", path.stem)),
        to=str(data.get("to", path.parent.parent.name)),
        kind=str(data.get("kind", "")),
        body=data.get("body") if isinstance(data.get("body"), dict) else {},
        path=path,
        sender=str(data.get("from", "unknown")),
        ts=str(data.get("ts", "")),
        extras=extras,
    )


def read_inbox(
    box: str,
    *,
    root: str | os.PathLike[str] | None = None,
    state: str = "inbox",
) -> Iterator[Message]:
    """Yield messages in ULID order from ``<root>/<box>/<state>/``."""
    _check_box(box)
    if state not in _SUBDIRS:
        raise IPCError(f"unknown ipc state dir: {state!r}")
    base = ensure_layout(root)
    folder = base / box / state
    try:
        entries = sorted(p for p in folder.iterdir() if p.suffix == ".json")
    except FileNotFoundError:
        return
    for path in entries:
        yield _load_message(path)


def _move(message: Message, new_state: str) -> Message:
    """Rename ``message.path`` into the sibling ``new_state`` directory."""
    if new_state not in _SUBDIRS:
        raise IPCError(f"unknown ipc state dir: {new_state!r}")
    src = message.path
    if not src.exists():
        raise IPCError(f"cannot move missing ipc file: {src}")
    dest_dir = src.parent.parent / new_state
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / src.name
    try:
        os.replace(src, dest)
    except OSError as exc:
        raise IPCError(f"rename {src} → {dest} failed: {exc}") from exc
    return Message(
        id=message.id,
        to=message.to,
        kind=message.kind,
        body=message.body,
        path=dest,
        sender=message.sender,
        ts=message.ts,
        extras=dict(message.extras),
    )


def mark_processing(message: Message) -> Message:
    """Move ``message`` from its current state directory to ``processing/``."""
    return _move(message, "processing")


def mark_done(message: Message) -> Message:
    """Move ``message`` to ``done/`` after successful handling."""
    return _move(message, "done")


def mark_failed(message: Message, *, reason: str | None = None) -> Message:
    """Move ``message`` to ``failed/``; ``reason`` is appended to extras on disk."""
    if reason is not None:
        moved = _move(message, "failed")
        try:
            payload = moved.to_payload()
            payload.setdefault("error", {})["reason"] = reason
            with open(moved.path, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, ensure_ascii=False, sort_keys=True)
                fh.flush()
                os.fsync(fh.fileno())
        except OSError as exc:
            raise IPCError(f"failed to annotate failure at {moved.path}: {exc}") from exc
        return Message(
            id=moved.id,
            to=moved.to,
            kind=moved.kind,
            body=moved.body,
            path=moved.path,
            sender=moved.sender,
            ts=moved.ts,
            extras={**moved.extras, "error": {"reason": reason}},
        )
    return _move(message, "failed")


__all__ = [
    "Message",
    "VALID_BOXES",
    "DEFAULT_ROOT",
    "ensure_layout",
    "write_message",
    "read_inbox",
    "mark_processing",
    "mark_done",
    "mark_failed",
]
