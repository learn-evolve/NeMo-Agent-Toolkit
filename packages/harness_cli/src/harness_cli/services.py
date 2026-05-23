"""Small pidfile supervisor for `harness up` / `harness down`."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_STATE_DIR = REPO_ROOT / "state" / "agents" / "continuous"
DEFAULT_LOG_DIR = REPO_ROOT / "state" / "logs" / "continuous"
DEFAULT_SKILLS_ROOT = Path.home() / "skills"


@dataclass(frozen=True)
class ServiceSpec:
    name: str
    argv: tuple[str, ...]
    required: bool = False
    env: tuple[tuple[str, str], ...] = ()

    def resolved_argv(self, *, skills_root: Path = DEFAULT_SKILLS_ROOT) -> list[str]:
        out: list[str] = []
        for part in self.argv:
            out.append(
                part.replace("{python}", sys.executable)
                .replace("{skills_root}", str(skills_root))
                .replace("{home}", str(Path.home()))
            )
        return out


@dataclass(frozen=True)
class ServiceResult:
    name: str
    status: str
    pid: int | None = None
    pid_file: Path | None = None
    log_file: Path | None = None
    command: list[str] | None = None
    detail: str | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "status": self.status,
            "pid": self.pid,
            "pid_file": str(self.pid_file) if self.pid_file else None,
            "log_file": str(self.log_file) if self.log_file else None,
            "command": self.command,
            "detail": self.detail,
        }


BASE_SERVICES: tuple[ServiceSpec, ...] = (
    ServiceSpec(
        "low-ingest",
        ("{python}", "{skills_root}/low-ingest/skill.py", "start"),
        env=(
            ("HARNESS_INGEST_ASSUME_AGENT_SERVICES", "1"),
            ("HARNESS_INGEST_ENABLE_SUBPROCESS", "0"),
            ("HARNESS_ROUTE_LOG_MIN_INTERVAL_S", "10.0"),
        ),
    ),
    ServiceSpec(
        "narrator",
        ("{python}", "{skills_root}/narrator/skill.py"),
        env=(
            ("HARNESS_NARRATOR_SHIM_URL", "http://127.0.0.1:11438/v1/chat/completions"),
            ("HARNESS_NARRATOR_MODEL", "sonnet"),
            ("HARNESS_NARRATOR_MAX_TOKENS", "2048"),
        ),
    ),
    ServiceSpec("sysmon", ("{python}", "{skills_root}/sysmon/skill.py")),
    ServiceSpec(
        "mid-corrector",
        ("{python}", "{home}/agents/mid-corrector/agent.py", "serve"),
        env=(
            ("HARNESS_ANTHROPIC_BASE_URL", "http://127.0.0.1:11438"),
            ("HARNESS_MID_MODEL", "sonnet"),
            ("HARNESS_MID_MAX_TOKENS", "8192"),
        ),
    ),
    ServiceSpec("mid-watchdog", ("{python}", "{home}/agents/mid-watchdog/agent.py", "serve")),
    ServiceSpec("mid-skill-tester", ("{python}", "{home}/agents/mid-skill-tester/agent.py", "serve")),
    ServiceSpec(
        "high-planner",
        ("{python}", "{home}/agents/high-planner/agent.py", "serve"),
        env=(
            ("HARNESS_ANTHROPIC_BASE_URL", "http://127.0.0.1:11438"),
            ("HIGH_CLAUDE_MODEL", "sonnet"),
            ("HIGH_CLAUDE_MAX_TOKENS", "65536"),
        ),
    ),
    ServiceSpec(
        "high-postmortem",
        ("{python}", "{home}/agents/high-postmortem/agent.py", "serve"),
        env=(
            ("HARNESS_ANTHROPIC_BASE_URL", "http://127.0.0.1:11438"),
            ("HIGH_CLAUDE_MODEL", "sonnet"),
            ("HIGH_CLAUDE_MAX_TOKENS", "65536"),
        ),
    ),
    ServiceSpec(
        "high-skill-author",
        ("{python}", "{home}/agents/high-skill-author/agent.py", "serve"),
        env=(
            ("HARNESS_LLM_SHIM_URL", "http://127.0.0.1:11435"),
            ("HARNESS_SKILL_AUTHOR_MODEL", "gpt-5.5-fast"),
            ("HARNESS_SKILL_AUTHOR_MAX_TOKENS", "65536"),
        ),
    ),
    ServiceSpec(
        "bt-author",
        ("{python}", "{skills_root}/bt-author/skill.py", "serve"),
        env=(
            ("HARNESS_BT_AUTHOR_SHIM_URL", "http://127.0.0.1:11438/v1/chat/completions"),
            ("HARNESS_BT_AUTHOR_MODEL", "sonnet"),
            ("HARNESS_BT_AUTHOR_MAX_TOKENS", "32768"),
        ),
    ),
    ServiceSpec(
        "bt-responder",
        ("{python}", "{skills_root}/behavior-tree-runner/skill.py", "respond"),
        env=(
            ("HARNESS_BT_RESPONDER_SHIM_URL", "http://127.0.0.1:11438/v1/chat/completions"),
            ("HARNESS_BT_RESPONDER_MODEL", "sonnet"),
            ("HARNESS_BT_RESPONDER_MAX_TOKENS", "8192"),
        ),
    ),
    ServiceSpec(
        "bt-refine-bridge",
        ("{python}", "{skills_root}/bt_refine_bridge/skill.py", "serve"),
        env=(
            ("BT_REFINE_BRIDGE_MODEL", "sonnet"),
            ("BT_REFINE_BRIDGE_TIMEOUT_S", "120.0"),
        ),
    ),
)

MOTION_SERVICES: tuple[ServiceSpec, ...] = (
    ServiceSpec("launch_arm_stack", ("{python}", "{skills_root}/launch_arm_stack/skill.py")),
)


def service_specs(*, with_motion: bool = False) -> list[ServiceSpec]:
    specs = list(BASE_SERVICES)
    if with_motion:
        specs.extend(MOTION_SERVICES)
    return specs


def start_services(
    specs: list[ServiceSpec],
    *,
    state_dir: Path = DEFAULT_STATE_DIR,
    log_dir: Path = DEFAULT_LOG_DIR,
    skills_root: Path = DEFAULT_SKILLS_ROOT,
    dry_run: bool = False,
) -> list[ServiceResult]:
    state_dir.mkdir(parents=True, exist_ok=True)
    log_dir.mkdir(parents=True, exist_ok=True)
    results: list[ServiceResult] = []
    for spec in specs:
        pid_file = state_dir / f"{spec.name}.pid"
        log_file = log_dir / f"{spec.name}.log"
        existing_pid = read_live_pid(pid_file)
        if existing_pid is not None:
            results.append(ServiceResult(spec.name, "already_running", existing_pid, pid_file, log_file))
            continue
        argv = spec.resolved_argv(skills_root=skills_root)
        executable = Path(argv[1]) if len(argv) > 1 and argv[0] == sys.executable else Path(argv[0])
        if not executable.exists():
            status = "missing_required" if spec.required else "skipped_missing"
            results.append(ServiceResult(spec.name, status, pid_file=pid_file, log_file=log_file, command=argv))
            continue
        if dry_run:
            results.append(ServiceResult(spec.name, "would_start", pid_file=pid_file, log_file=log_file, command=argv))
            continue
        with log_file.open("ab") as log:
            env = {
                **os.environ,
                "HARNESS_ROOT": str(REPO_ROOT),
                "HARNESS_SKILLS_ROOT": str(skills_root),
                "HARNESS_AGENTS_ROOT": str(Path.home() / "agents"),
                "HARNESS_REASONING_BASE_URL": os.environ.get("HARNESS_REASONING_BASE_URL", "http://127.0.0.1:11435"),
                "HARNESS_REASONING_MODEL": os.environ.get("HARNESS_REASONING_MODEL", "gpt-5.5-fast"),
                "HARNESS_VLM_MODEL": os.environ.get("HARNESS_VLM_MODEL", "gpt-5.5-fast"),
                "HARNESS_BAG_RECORD": os.environ.get("HARNESS_BAG_RECORD", "0"),
                "VLM_SHIM_URL": os.environ.get("VLM_SHIM_URL", "http://127.0.0.1:11435/v1/chat/completions"),
                "VLM_SHIM_MODEL": os.environ.get("VLM_SHIM_MODEL", "gpt-5.5-fast"),
                "VLM_CRITIC_MODEL": os.environ.get("VLM_CRITIC_MODEL", "gpt-5.5-fast"),
                "SCENE_CRITIC_MODEL": os.environ.get("SCENE_CRITIC_MODEL", "gpt-5.5-fast"),
                **dict(spec.env),
            }
            proc = subprocess.Popen(
                argv,
                cwd=str(REPO_ROOT),
                env=env,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        pid_file.write_text(f"{proc.pid}\n", encoding="utf-8")
        results.append(ServiceResult(spec.name, "started", proc.pid, pid_file, log_file, argv))
    return results


def stop_services(
    *,
    state_dir: Path = DEFAULT_STATE_DIR,
    timeout_s: float = 5.0,
) -> list[ServiceResult]:
    if not state_dir.exists():
        return []
    results: list[ServiceResult] = []
    for pid_file in sorted(state_dir.glob("*.pid"), reverse=True):
        name = pid_file.stem
        pid = _read_pid(pid_file)
        if pid is None:
            pid_file.unlink(missing_ok=True)
            results.append(ServiceResult(name, "removed_stale_pidfile", pid_file=pid_file))
            continue
        if not is_pid_alive(pid):
            pid_file.unlink(missing_ok=True)
            results.append(ServiceResult(name, "not_running", pid=pid, pid_file=pid_file))
            continue
        _terminate_process_group(pid)
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline and is_pid_alive(pid):
            time.sleep(0.05)
        if is_pid_alive(pid):
            _kill_process_group(pid)
            status = "killed"
        else:
            status = "stopped"
        pid_file.unlink(missing_ok=True)
        results.append(ServiceResult(name, status, pid=pid, pid_file=pid_file))
    return results


def read_live_pid(pid_file: Path) -> int | None:
    pid = _read_pid(pid_file)
    if pid is None:
        return None
    return pid if is_pid_alive(pid) else None


def is_pid_alive(pid: int) -> bool:
    stat_path = Path("/proc") / str(pid) / "stat"
    try:
        fields = stat_path.read_text(encoding="utf-8", errors="replace").split()
    except (FileNotFoundError, ProcessLookupError):
        fields = []
    if len(fields) > 2 and fields[2] == "Z":
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _read_pid(pid_file: Path) -> int | None:
    try:
        return int(pid_file.read_text(encoding="utf-8").strip())
    except (FileNotFoundError, ValueError):
        return None


def _terminate_process_group(pid: int) -> None:
    try:
        os.killpg(pid, signal.SIGTERM)
    except ProcessLookupError:
        return


def _kill_process_group(pid: int) -> None:
    try:
        os.killpg(pid, signal.SIGKILL)
    except ProcessLookupError:
        return
