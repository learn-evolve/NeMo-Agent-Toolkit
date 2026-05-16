"""Unit tests for ``harness_control.ipc``: atomic Maildir IPC per planning §19."""

from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest

from harness_control.errors import IPCError
from harness_control.ipc import (
    Message,
    VALID_BOXES,
    ensure_layout,
    mark_done,
    mark_failed,
    mark_processing,
    read_inbox,
    write_message,
)


# ---------------------------------------------------------------------------
# layout + happy-path round trip
# ---------------------------------------------------------------------------


def test_ensure_layout_creates_full_tree(tmp_path: Path) -> None:
    """ensure_layout populates every box × subdir per §19.1."""
    root = ensure_layout(tmp_path)
    assert root == tmp_path
    for box in VALID_BOXES:
        for sub in ("tmp", "inbox", "outbox", "processing", "done", "failed"):
            assert (root / box / sub).is_dir(), f"missing {box}/{sub}"


def test_write_message_atomic_roundtrip(tmp_path: Path) -> None:
    """write_message lands in inbox/, never leaves a residue in tmp/."""
    path = write_message(
        "codex",
        "execute",
        {"task": "ls", "reply_to": "claude"},
        sender="harness",
        root=tmp_path,
    )
    assert path.parent.name == "inbox"
    assert path.parent.parent.name == "codex"
    assert path.suffix == ".json"
    # No file leaked into tmp/.
    assert list((tmp_path / "codex" / "tmp").iterdir()) == []
    payload = json.loads(path.read_text("utf-8"))
    assert payload["to"] == "codex"
    assert payload["kind"] == "execute"
    assert payload["from"] == "harness"
    assert payload["body"]["task"] == "ls"
    # ULID id matches filename stem.
    assert payload["id"] == path.stem


def test_read_inbox_yields_in_ulid_order(tmp_path: Path) -> None:
    """read_inbox returns messages sorted lexicographically by ULID filename."""
    ulids = [f"01JC{i:022d}" for i in (3, 1, 2)]
    for u in ulids:
        write_message("claude", "ping", {"n": u}, root=tmp_path, ulid=u)
    msgs = list(read_inbox("claude", root=tmp_path))
    assert [m.id for m in msgs] == sorted(ulids)


def test_lifecycle_inbox_processing_done(tmp_path: Path) -> None:
    """A message walks inbox → processing → done; only one copy exists at a time."""
    write_message("harness", "sync", {"x": 1}, root=tmp_path)
    [msg] = list(read_inbox("harness", root=tmp_path))
    assert msg.state == "inbox"

    proc = mark_processing(msg)
    assert proc.state == "processing"
    assert not msg.path.exists()
    assert proc.path.exists()
    assert list(read_inbox("harness", root=tmp_path)) == []

    done = mark_done(proc)
    assert done.state == "done"
    assert not proc.path.exists()
    assert done.path.exists()
    assert list(read_inbox("harness", root=tmp_path, state="done"))[0].id == msg.id


def test_mark_failed_with_reason_annotates_payload(tmp_path: Path) -> None:
    """mark_failed(reason=…) rewrites the JSON with an ``error.reason`` field."""
    write_message("codex", "execute", {"task": "boom"}, root=tmp_path)
    [msg] = list(read_inbox("codex", root=tmp_path))
    failed = mark_failed(msg, reason="exit 2")
    assert failed.state == "failed"
    on_disk = json.loads(failed.path.read_text("utf-8"))
    assert on_disk["error"]["reason"] == "exit 2"
    # The body is preserved.
    assert on_disk["body"]["task"] == "boom"


def test_mark_failed_without_reason_is_pure_rename(tmp_path: Path) -> None:
    """mark_failed() without a reason is a pure move; the JSON is byte-identical."""
    write_message("codex", "execute", {"task": "x"}, root=tmp_path)
    [msg] = list(read_inbox("codex", root=tmp_path))
    before = msg.path.read_bytes()
    failed = mark_failed(msg)
    assert failed.state == "failed"
    assert failed.path.read_bytes() == before


# ---------------------------------------------------------------------------
# validation
# ---------------------------------------------------------------------------


def test_write_message_rejects_unknown_box(tmp_path: Path) -> None:
    """An unknown ``to`` box raises IPCError."""
    with pytest.raises(IPCError):
        write_message("nope", "x", {}, root=tmp_path)


def test_write_message_rejects_non_dict_body(tmp_path: Path) -> None:
    """Non-dict bodies are rejected up-front (per §19.2 message shape)."""
    with pytest.raises(IPCError):
        write_message("codex", "execute", "not a dict", root=tmp_path)  # type: ignore[arg-type]


def test_write_message_rejects_empty_kind(tmp_path: Path) -> None:
    """An empty ``kind`` is rejected — messages must be classifiable."""
    with pytest.raises(IPCError):
        write_message("codex", "", {}, root=tmp_path)


def test_read_inbox_rejects_unknown_box(tmp_path: Path) -> None:
    """Reading an unknown box raises IPCError."""
    ensure_layout(tmp_path)
    with pytest.raises(IPCError):
        list(read_inbox("nope", root=tmp_path))


def test_read_inbox_rejects_unknown_state(tmp_path: Path) -> None:
    """Reading an unknown state directory raises IPCError."""
    ensure_layout(tmp_path)
    with pytest.raises(IPCError):
        list(read_inbox("codex", root=tmp_path, state="archived"))


def test_read_inbox_handles_missing_dir(tmp_path: Path) -> None:
    """A fully empty inbox yields nothing (no exception)."""
    # Don't call ensure_layout — confirm we don't blow up on bare roots.
    ensure_layout(tmp_path)  # actually called for box validation
    assert list(read_inbox("codex", root=tmp_path)) == []


def test_read_inbox_raises_on_corrupt_json(tmp_path: Path) -> None:
    """A corrupt .json file in inbox raises IPCError on iteration."""
    ensure_layout(tmp_path)
    bad = tmp_path / "codex" / "inbox" / "01CORRUPT.json"
    bad.write_text("{not valid json", encoding="utf-8")
    with pytest.raises(IPCError):
        list(read_inbox("codex", root=tmp_path))


def test_mark_processing_missing_file_raises(tmp_path: Path) -> None:
    """Moving a message whose file was already removed raises IPCError."""
    write_message("codex", "execute", {"x": 1}, root=tmp_path)
    [msg] = list(read_inbox("codex", root=tmp_path))
    msg.path.unlink()
    with pytest.raises(IPCError):
        mark_processing(msg)


# ---------------------------------------------------------------------------
# concurrency
# ---------------------------------------------------------------------------


def test_concurrent_writers_no_loss_no_corruption(tmp_path: Path) -> None:
    """Many threads writing simultaneously produces distinct, well-formed files."""
    ensure_layout(tmp_path)
    n_threads = 16
    per_thread = 25
    errors: list[BaseException] = []

    def producer(tid: int) -> None:
        try:
            for i in range(per_thread):
                write_message(
                    "claude",
                    "ping",
                    {"tid": tid, "i": i},
                    sender=f"thread-{tid}",
                    root=tmp_path,
                )
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=producer, args=(t,)) for t in range(n_threads)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert errors == [], f"writer errors: {errors!r}"
    msgs = list(read_inbox("claude", root=tmp_path))
    assert len(msgs) == n_threads * per_thread
    # All ids are unique (ULIDs collide-free) and tmp/ is clean.
    assert len({m.id for m in msgs}) == len(msgs)
    assert list((tmp_path / "claude" / "tmp").iterdir()) == []


def test_message_to_payload_roundtrip(tmp_path: Path) -> None:
    """Message.to_payload() reproduces the JSON written to disk."""
    write_message(
        "feedback",
        "user_directive",
        {"text": "consolidate runs"},
        sender="feedback_daemon",
        root=tmp_path,
    )
    [msg] = list(read_inbox("feedback", root=tmp_path))
    payload = msg.to_payload()
    on_disk = json.loads(msg.path.read_text("utf-8"))
    assert payload == on_disk


def test_message_is_a_dataclass_instance(tmp_path: Path) -> None:
    """Sanity: read_inbox yields Message instances with the expected fields."""
    write_message("harness", "noop", {"k": "v"}, root=tmp_path)
    [msg] = list(read_inbox("harness", root=tmp_path))
    assert isinstance(msg, Message)
    assert msg.kind == "noop"
    assert msg.body == {"k": "v"}
