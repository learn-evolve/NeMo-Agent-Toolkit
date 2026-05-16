"""JsonlWriter round-trip + daily rotation tests."""

from __future__ import annotations

import gzip
import json
from datetime import datetime, timezone
from pathlib import Path

from harness_logging.writer import FakeClock, JsonlWriter


def _entry(seq: int) -> dict:
    """Build a minimal log entry."""
    return {
        "ts": "2026-05-16T00:00:00Z",
        "level": "info",
        "comp": "t",
        "event": "x.y",
        "trial_id": "t",
        "seq": seq,
        "data": {},
    }


def test_round_trip(tmp_path: Path) -> None:
    """Writer appends one JSON line per call; lines round-trip exactly."""
    w = JsonlWriter(tmp_path / "log.jsonl")
    for i in range(5):
        w.write(_entry(i))
    w.close()
    dated = next(tmp_path.glob("log.*.jsonl"))
    lines = dated.read_text(encoding="utf-8").strip().split("\n")
    assert len(lines) == 5
    assert json.loads(lines[2])["seq"] == 2


def test_daily_rotation_gzips_previous(tmp_path: Path) -> None:
    """Crossing midnight closes + gzips yesterday's file."""
    clock = FakeClock(datetime(2026, 5, 16, 23, 59, 0, tzinfo=timezone.utc))
    w = JsonlWriter(tmp_path / "log.jsonl", clock=clock)
    w.write(_entry(0))
    # Advance past midnight.
    clock.advance(minutes=2)
    w.write(_entry(1))
    w.close()
    # Yesterday's file should now be gzipped.
    gz = tmp_path / "log.2026-05-16.jsonl.gz"
    today = tmp_path / "log.2026-05-17.jsonl"
    assert gz.exists(), f"expected {gz} to exist; saw {list(tmp_path.iterdir())}"
    assert today.exists()
    with gzip.open(gz, "rt", encoding="utf-8") as fh:
        old_lines = fh.read().strip().split("\n")
    assert json.loads(old_lines[0])["seq"] == 0
    new_lines = today.read_text(encoding="utf-8").strip().split("\n")
    assert json.loads(new_lines[0])["seq"] == 1


def test_thread_safety_sequential(tmp_path: Path) -> None:
    """Writes from many threads do not interleave inside a JSON line."""
    import threading

    w = JsonlWriter(tmp_path / "log.jsonl")
    threads = [threading.Thread(target=lambda i=i: w.write(_entry(i))) for i in range(50)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    w.close()
    dated = next(tmp_path.glob("log.*.jsonl"))
    lines = dated.read_text(encoding="utf-8").strip().split("\n")
    assert len(lines) == 50
    # Each line must parse.
    for ln in lines:
        json.loads(ln)
