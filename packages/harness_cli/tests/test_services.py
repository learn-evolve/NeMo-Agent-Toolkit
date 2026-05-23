from __future__ import annotations

import sys
import time

from harness_cli.services import ServiceSpec, is_pid_alive, start_services, stop_services


def test_start_services_dry_run_reports_command(tmp_path) -> None:
    script = tmp_path / "service.py"
    script.write_text("print('ready')\n", encoding="utf-8")

    results = start_services(
        [ServiceSpec("demo", ("{python}", str(script)))],
        state_dir=tmp_path / "state",
        log_dir=tmp_path / "logs",
        dry_run=True,
    )

    assert results[0].status == "would_start"
    assert results[0].command == [sys.executable, str(script)]
    assert not (tmp_path / "state" / "demo.pid").exists()


def test_start_services_is_idempotent_and_down_stops_process(tmp_path) -> None:
    script = tmp_path / "service.py"
    marker = tmp_path / "ready"
    script.write_text(
        "from pathlib import Path\n"
        "import signal, sys, time\n"
        f"Path({str(marker)!r}).write_text('ready')\n"
        "signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))\n"
        "while True: time.sleep(0.1)\n",
        encoding="utf-8",
    )
    state_dir = tmp_path / "state"
    log_dir = tmp_path / "logs"

    started = start_services(
        [ServiceSpec("demo", ("{python}", str(script)))],
        state_dir=state_dir,
        log_dir=log_dir,
    )
    pid = started[0].pid
    assert started[0].status == "started"
    assert pid is not None
    for _ in range(50):
        if marker.exists():
            break
        time.sleep(0.05)
    assert marker.exists()

    again = start_services(
        [ServiceSpec("demo", ("{python}", str(script)))],
        state_dir=state_dir,
        log_dir=log_dir,
    )
    assert again[0].status == "already_running"
    assert again[0].pid == pid

    stopped = stop_services(state_dir=state_dir)
    assert stopped[0].status in {"stopped", "killed"}
    assert not (state_dir / "demo.pid").exists()
    time.sleep(0.1)
    assert not is_pid_alive(pid)
