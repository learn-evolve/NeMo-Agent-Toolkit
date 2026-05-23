"""Structlog configuration shared by every harness process.

Usage:

    from harness_core.logging import configure_logging, get_logger, bind_context

    configure_logging(process="bridge", log_dir="state/logs", console=True)
    log = get_logger(__name__)

    with bind_context(trial_id="t-001", agent_name="planner"):
        log.info("dispatching", channel="ctl.agent.planner.invoke")

Calling :func:`configure_logging` is idempotent within a process; the
second call updates handlers without duplicating them.
"""

from __future__ import annotations

import contextlib
import logging
import logging.handlers
import os
import sys
import time
from collections.abc import Iterator
from contextvars import ContextVar
from pathlib import Path
from typing import Any

import structlog

_CONFIGURED: dict[str, Any] = {"done": False}

# ContextVars are the structlog way to attach per-task fields without
# threading them through every call site. The bridge sets `trial_id`
# when a ctl.trial.start arrives; workflows set `agent_name` from
# their FunctionBase.instance_name; the bus client sets `span_id` on
# every publish.
_TRIAL_ID: ContextVar[str | None] = ContextVar("trial_id", default=None)
_AGENT_NAME: ContextVar[str | None] = ContextVar("agent_name", default=None)
_SPAN_ID: ContextVar[str | None] = ContextVar("span_id", default=None)


def _ctx_processor(_logger: Any, _name: str, event_dict: dict[str, Any]) -> dict[str, Any]:
    """Inject ContextVar fields into every event without thread-locals."""
    for var, key in ((_TRIAL_ID, "trial_id"), (_AGENT_NAME, "agent_name"), (_SPAN_ID, "span_id")):
        value = var.get()
        if value is not None and key not in event_dict:
            event_dict[key] = value
    return event_dict


def _epoch_processor(_logger: Any, _name: str, event_dict: dict[str, Any]) -> dict[str, Any]:
    """Use unix epoch floats so log lines round-trip into LogEntry directly."""
    event_dict.setdefault("ts", time.time())
    return event_dict


def get_log_dir() -> Path:
    """Resolve the per-process log directory, honouring HARNESS_LOG_DIR."""
    env = os.environ.get("HARNESS_LOG_DIR")
    if env:
        return Path(env)
    repo_root = Path(__file__).resolve().parents[5]
    return repo_root / "state" / "logs"


def configure_logging(
    *,
    process: str = "harness",
    log_dir: str | os.PathLike[str] | None = None,
    level: int | str = "INFO",
    console: bool | None = None,
    json_only: bool = False,
    max_bytes: int = 16 * 1024 * 1024,
    backup_count: int = 4,
) -> Path:
    """Wire up structlog + stdlib logging.

    Returns the path to the rotating log file so callers can show it.

    Args:
        process: short identifier used in the log filename ``<process>.log``.
        log_dir: override the default ``state/logs/`` location.
        level: minimum severity to emit.
        console: emit a pretty console renderer (default: True when stderr is a TTY).
        json_only: emit JSON to console too — useful when piping into log-stream.
        max_bytes, backup_count: rotating-file-handler tunables.
    """
    target_dir = Path(log_dir) if log_dir is not None else get_log_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    log_path = target_dir / f"{process}.log"

    use_console = sys.stderr.isatty() if console is None else console
    log_level = logging.getLevelName(level) if isinstance(level, str) else level

    shared_processors: list[Any] = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        _ctx_processor,
        _epoch_processor,
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
    ]

    file_handler = logging.handlers.RotatingFileHandler(
        log_path, maxBytes=max_bytes, backupCount=backup_count, encoding="utf-8"
    )
    file_handler.setLevel(log_level)
    file_handler.setFormatter(
        logging.Formatter("%(message)s")
    )
    file_handler.addFilter(_StructlogJSONFilter())

    handlers: list[logging.Handler] = [file_handler]
    if use_console:
        stream = logging.StreamHandler()
        stream.setLevel(log_level)
        stream.setFormatter(logging.Formatter("%(message)s"))
        if json_only:
            stream.addFilter(_StructlogJSONFilter())
        else:
            stream.addFilter(_StructlogPrettyFilter())
        handlers.append(stream)

    root = logging.getLogger()
    # Wipe any handlers from prior configure_logging() / pytest captures so
    # we don't multi-emit. We deliberately do NOT touch other loggers — they
    # propagate to root.
    for h in list(root.handlers):
        root.removeHandler(h)
    for h in handlers:
        root.addHandler(h)
    root.setLevel(log_level)

    structlog.configure(
        processors=shared_processors
        + [
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(log_level),
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )

    _CONFIGURED["done"] = True
    _CONFIGURED["process"] = process
    _CONFIGURED["log_path"] = log_path
    return log_path


class _StructlogJSONFilter(logging.Filter):
    """Render the record's `msg` (always a dict from structlog) as JSON."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            payload = record.msg if isinstance(record.msg, dict) else {"event": str(record.msg)}
        except Exception:
            payload = {"event": record.getMessage()}
        import json
        record.msg = json.dumps(payload, default=str, sort_keys=False)
        record.args = ()
        return True


class _StructlogPrettyFilter(logging.Filter):
    """Human-friendly console rendering. Keeps fields colon-separated."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, dict):
            d = dict(record.msg)
            event = d.pop("event", "")
            ts = d.pop("ts", None)
            level = d.pop("level", record.levelname.lower())
            extras = " ".join(f"{k}={v}" for k, v in d.items())
            head = f"[{level:<5}]"
            if ts:
                head = f"{ts:.3f} {head}"
            record.msg = f"{head} {event} {extras}".rstrip()
        return True


def get_logger(name: str | None = None) -> structlog.stdlib.BoundLogger:
    """Return a bound structlog logger. Auto-configures if needed."""
    if not _CONFIGURED["done"]:
        configure_logging()
    return structlog.get_logger(name)


@contextlib.contextmanager
def bind_context(
    *,
    trial_id: str | None = None,
    agent_name: str | None = None,
    span_id: str | None = None,
) -> Iterator[None]:
    """Push trial_id / agent_name / span_id ContextVars for the block."""
    tokens = []
    if trial_id is not None:
        tokens.append((_TRIAL_ID, _TRIAL_ID.set(trial_id)))
    if agent_name is not None:
        tokens.append((_AGENT_NAME, _AGENT_NAME.set(agent_name)))
    if span_id is not None:
        tokens.append((_SPAN_ID, _SPAN_ID.set(span_id)))
    try:
        yield
    finally:
        for var, token in reversed(tokens):
            var.reset(token)


def clear_context() -> None:
    """Reset all context vars to defaults (mostly used in tests)."""
    for var in (_TRIAL_ID, _AGENT_NAME, _SPAN_ID):
        try:
            var.set(None)
        except LookupError:
            pass
