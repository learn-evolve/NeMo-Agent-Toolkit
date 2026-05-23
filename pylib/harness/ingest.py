"""ingest — LLM-ingestion bundler for per-skill eval runs.

Turns the artifacts produced by ``harness skill-eval`` (under
``runs/_skill_eval/<skill>/<ts>/``) plus the skill's source-of-truth
files (``~/skills/<name>/SKILL.md``, ``SUCCESS.md``, ``skill.py``,
``lessons.jsonl``) into a single structured *bundle* that the continual
-learning loop can hand to either Codex (code-first) or Claude
(behavior-first) for feedback.

The public surface is six functions:

  - :func:`build_bundle` — gather the bundle dict from disk.
  - :func:`format_for_codex` — render a Codex-flavored prompt string.
  - :func:`format_for_claude` — render an Anthropic Messages payload
    (system + user with optional image content blocks).
  - :func:`submit_to_codex` — POST the Codex prompt to the local shim's
    OpenAI-compatible chat completions endpoint.
  - :func:`submit_to_claude` — POST the Anthropic payload to the local
    shim's Messages endpoint.
  - :func:`save_response` — persist the model's reply alongside the run.

All file paths are resolved through ``$HOME`` / ``HARNESS_ROOT`` /
``HARNESS_SKILLS_ROOT`` so the same module works in dev and in the
deployed harness without tweaks. Submit functions are best-effort: when
the shim is unreachable they return a structured ``{"error": ...}``
record instead of raising, and the caller can still persist the bundle
to disk for offline replay.
"""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

# Third-party deps that are already in the harness venv.
import requests  # type: ignore[import-not-found]
import yaml  # type: ignore[import-not-found]


# ----------------------------- path resolution -----------------------------

def _harness_root() -> Path:
    return Path(os.environ.get(
        "HARNESS_ROOT", Path.home() / ".learning-harness"))


def _skills_root() -> Path:
    return Path(os.environ.get(
        "HARNESS_SKILLS_ROOT", Path.home() / "skills"))


def _runs_root() -> Path:
    return Path(os.environ.get(
        "HARNESS_RUNS_ROOT", _harness_root() / "runs"))


def _skill_eval_root() -> Path:
    return _runs_root() / "_skill_eval"


def _shim_url() -> str:
    """Base URL of the local LLM shim (without trailing slash)."""
    raw = os.environ.get(
        "HARNESS_LLM_SHIM_URL",
        os.environ.get("HARNESS_CLAUDE_SHIM_URL", "http://127.0.0.1:11435"),
    )
    return raw.rstrip("/")


# Default models — overridable by env so the same harness can route
# Codex-flavored prompts to a code model and Claude-flavored prompts to
# the Anthropic-compatible endpoint of the shim.
_DEFAULT_CODEX_MODEL = os.environ.get(
    "HARNESS_INGEST_CODEX_MODEL",
    os.environ.get("HARNESS_REASONING_MODEL", "gpt-5.3-codex"),
)
_DEFAULT_CLAUDE_MODEL = os.environ.get(
    "HARNESS_INGEST_CLAUDE_MODEL", "claude-opus-4-7"
)
_DEFAULT_MAX_TOKENS = int(os.environ.get("HARNESS_INGEST_MAX_TOKENS", "4096"))


# ----------------------------- run discovery -------------------------------

def _run_dir(skill: str, ts: Optional[str]) -> Path:
    """Resolve the eval-run directory for ``skill`` (default: latest ``ts``).

    Raises ``FileNotFoundError`` if no run directory exists; that gives
    the CLI a clean exit path before it tries to bundle anything.
    """
    base = _skill_eval_root() / skill
    if not base.is_dir():
        raise FileNotFoundError(
            f"no eval runs for skill {skill!r}: {base} does not exist"
        )
    if ts:
        path = base / ts
        if not path.is_dir():
            raise FileNotFoundError(
                f"eval run not found: {path}"
            )
        return path
    runs = sorted(
        (p for p in base.iterdir() if p.is_dir()),
        key=lambda p: p.name,
        reverse=True,
    )
    if not runs:
        raise FileNotFoundError(
            f"no eval runs under {base}"
        )
    return runs[0]


def latest_ts(skill: str) -> Optional[str]:
    """Return the timestamp of the newest eval run for ``skill``, or None."""
    try:
        return _run_dir(skill, None).name
    except FileNotFoundError:
        return None


def iter_recent_runs(since: Optional[str] = None) -> Iterable[tuple[str, str]]:
    """Yield ``(skill, ts)`` for every eval run, optionally filtered.

    ``since`` is a lexicographically-comparable timestamp string (the
    same shape ``harness skill-eval`` uses); runs with ``ts < since``
    are skipped. Useful for bulk re-ingestion after a model swap.
    """
    base = _skill_eval_root()
    if not base.is_dir():
        return
    for skill_dir in sorted(base.iterdir()):
        if not skill_dir.is_dir():
            continue
        for run in sorted(skill_dir.iterdir()):
            if not run.is_dir():
                continue
            if since is not None and run.name < since:
                continue
            yield skill_dir.name, run.name


# ----------------------------- file helpers --------------------------------

def _read_text(path: Path, limit: Optional[int] = None) -> str:
    """Return the contents of ``path``, truncated to ``limit`` bytes/chars.

    Missing files become the empty string; this lets the bundler keep
    going when (e.g.) a brand-new skill has no SUCCESS.md yet.
    """
    if not path.is_file():
        return ""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    if limit is not None and len(text) > limit:
        return text[:limit]
    return text


def _split_frontmatter(text: str) -> tuple[dict, str]:
    """Split a markdown file with a leading ``---`` YAML block.

    Returns ``(frontmatter_dict, body)``. Bodies without frontmatter
    return ``({}, original_text)``. Malformed frontmatter falls back to
    the same shape so the rest of the bundle still composes.
    """
    if not text.startswith("---"):
        return {}, text
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}, text
    _, fm_raw, body = parts
    try:
        fm = yaml.safe_load(fm_raw) or {}
        if not isinstance(fm, dict):
            fm = {"_raw": fm}
    except yaml.YAMLError:
        fm = {}
    return fm, body.lstrip("\n")


def _read_jsonl(path: Path) -> list[dict]:
    """Load every JSON line from ``path``; skip malformed lines."""
    if not path.is_file():
        return []
    out: list[dict] = []
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return []
    for ln in text.splitlines():
        ln = ln.strip()
        if not ln:
            continue
        try:
            obj = json.loads(ln)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            out.append(obj)
    return out


def _head_tail(lines: list[str], head: int, tail: int) -> list[str]:
    """Return at most ``head`` lines from the start + ``tail`` from the end.

    If the file is smaller than ``head + tail`` we return it whole; in
    between we insert a single ``"... <n> lines elided ..."`` sentinel
    so the model can see how much was dropped.
    """
    n = len(lines)
    if n <= head + tail:
        return list(lines)
    elided = n - head - tail
    return (
        list(lines[:head])
        + [f"... {elided} lines elided ..."]
        + list(lines[-tail:])
    )


# ----------------------------- core bundle ---------------------------------

def build_bundle(skill: str, ts: str) -> dict:
    """Assemble a structured bundle for ``skill`` at run ``ts``.

    The returned dict is JSON-serializable. Keys (always present, even
    if some are empty strings) match the spec exactly:

      ``skill_meta``         — dict with SKILL.md frontmatter + first
                               500 chars of the body.
      ``skill_source``       — first 2000 chars of ``skill.py``.
      ``success_md``         — full SUCCESS.md text (verbatim).
      ``eval_report``        — full report.md text (verbatim).
      ``eval_summary``       — parsed summary.json (dict).
      ``bus_capture_sample`` — list of the first 50 + last 50 lines of
                               bus_capture.jsonl, each as a string.
      ``lessons_recent``     — last 20 records from lessons.jsonl,
                               newest first.
      ``frame_paths``        — POSIX-style relative paths (relative to
                               the run dir) of every JPEG under
                               ``frames/``, sorted.

    Plus a small ``meta`` block carrying ``skill``, ``ts``, ``run_dir``,
    and the bundler's own version string — handy for downstream replay.
    """
    skill_dir = _skills_root() / skill
    run_dir = _run_dir(skill, ts)

    skill_md_text = _read_text(skill_dir / "SKILL.md")
    fm, body = _split_frontmatter(skill_md_text)
    skill_meta = {
        "frontmatter": fm,
        "body_head": body[:500],
    }

    skill_source = _read_text(skill_dir / "skill.py", limit=2000)
    success_md = _read_text(skill_dir / "SUCCESS.md")
    eval_report = _read_text(run_dir / "report.md")

    summary_path = run_dir / "summary.json"
    eval_summary: dict = {}
    if summary_path.is_file():
        try:
            eval_summary = json.loads(summary_path.read_text(encoding="utf-8"))
            if not isinstance(eval_summary, dict):
                eval_summary = {"_value": eval_summary}
        except (OSError, json.JSONDecodeError):
            eval_summary = {}

    bus_capture_lines: list[str] = []
    bus_path = run_dir / "bus_capture.jsonl"
    if bus_path.is_file():
        try:
            bus_capture_lines = bus_path.read_text(
                encoding="utf-8", errors="replace"
            ).splitlines()
        except OSError:
            bus_capture_lines = []
    bus_capture_sample = _head_tail(bus_capture_lines, head=50, tail=50)

    # Lessons ledger: newest first. We import locally to avoid a hard
    # cycle when callers import ingest without the rest of pylib.
    try:
        from harness import lessons  # noqa: WPS433
        lessons_recent = lessons.recent(skill, n=20)
    except Exception:
        lessons_recent = []

    frame_paths: list[str] = []
    frames_dir = run_dir / "frames"
    if frames_dir.is_dir():
        for f in sorted(frames_dir.rglob("*")):
            if f.is_file() and f.suffix.lower() in (".jpg", ".jpeg", ".png"):
                frame_paths.append(str(f.relative_to(run_dir)))

    return {
        "meta": {
            "skill": skill,
            "ts": run_dir.name,
            "run_dir": str(run_dir),
            "skill_dir": str(skill_dir),
            "bundler_version": "1",
            "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        },
        "skill_meta": skill_meta,
        "skill_source": skill_source,
        "success_md": success_md,
        "eval_report": eval_report,
        "eval_summary": eval_summary,
        "bus_capture_sample": bus_capture_sample,
        "lessons_recent": lessons_recent,
        "frame_paths": frame_paths,
    }


# ----------------------------- formatting ----------------------------------

_CODEX_SYSTEM = (
    "You are reviewing a robot skill after an evaluation run. Suggest "
    "code changes if the failure mode is recurring. Focus on the "
    "skill.py implementation; prefer surgical, well-scoped patches "
    "over rewrites. If the run passed and no recurring failure mode is "
    "evident, say so explicitly and return an empty code_patches list."
)

_CLAUDE_SYSTEM = (
    "You are auditing a robot skill's behavior. Identify failure modes "
    "from the eval evidence (report.md, summary.json, bus capture, and "
    "frames if attached) and propose changes. Treat the SUCCESS.md "
    "criteria as ground truth for whether the skill met its contract. "
    "Distinguish root cause from symptom in your verdict."
)


def _lessons_block(lessons_recent: list[dict]) -> str:
    """Render a markdown bullet list of the recent lessons."""
    if not lessons_recent:
        return "(no prior lessons recorded for this skill)"
    lines: list[str] = []
    for rec in lessons_recent:
        outcome = rec.get("outcome", "UNKNOWN")
        fmode = rec.get("failure_mode") or ""
        ts = rec.get("ts", "")
        kind = rec.get("proposal_kind") or "none"
        pname = rec.get("proposal_name") or ""
        summary = (rec.get("summary") or "").replace("\n", " ").strip()
        head = f"- [{ts}] outcome={outcome}"
        if fmode:
            head += f" failure_mode={fmode}"
        head += f" proposal={kind}"
        if pname:
            head += f":{pname}"
        lines.append(head)
        if summary:
            lines.append(f"    {summary[:240]}")
    return "\n".join(lines)


def _frontmatter_block(skill_meta: dict) -> str:
    fm = skill_meta.get("frontmatter") or {}
    if not fm:
        return "(no frontmatter)"
    try:
        return yaml.safe_dump(fm, sort_keys=False).strip()
    except yaml.YAMLError:
        return json.dumps(fm, indent=2)


def format_for_codex(bundle: dict) -> str:
    """Build the Codex prompt string.

    Codex consumes plain text — we pre-concatenate the system + user
    framing so callers can drop the result straight into a chat
    completions ``messages[1].content`` slot if they want. The output
    contract at the bottom is structured JSON so the harness can
    machine-parse the response back into a patch set.
    """
    meta = bundle.get("meta", {})
    skill = meta.get("skill", "?")
    ts = meta.get("ts", "?")
    summary = bundle.get("eval_summary", {}) or {}
    summary_json = json.dumps(summary, indent=2)[:2000]
    bus_sample = "\n".join(bundle.get("bus_capture_sample", []))
    skill_md_head = bundle.get("skill_meta", {}).get("body_head", "")

    return (
        f"# Codex skill-review brief\n\n"
        f"System: {_CODEX_SYSTEM}\n\n"
        f"## Skill\n`{skill}` (eval run `{ts}`)\n\n"
        f"## SKILL.md frontmatter\n```yaml\n"
        f"{_frontmatter_block(bundle.get('skill_meta', {}))}\n```\n\n"
        f"## SKILL.md body (head)\n{skill_md_head}\n\n"
        f"## SUCCESS criteria (verbatim)\n{bundle.get('success_md','(none)')}\n\n"
        f"## Recent lessons (most recent first)\n"
        f"{_lessons_block(bundle.get('lessons_recent', []))}\n\n"
        f"## Eval report\n{bundle.get('eval_report','(none)')}\n\n"
        f"## Eval summary.json (truncated)\n```json\n{summary_json}\n```\n\n"
        f"## Bus capture sample (head 50 + tail 50)\n```\n{bus_sample}\n```\n\n"
        f"## Current skill.py (first 2000 chars)\n```python\n"
        f"{bundle.get('skill_source','')}\n```\n\n"
        f"## OUTPUT\n"
        f"Return a single JSON object with exactly these keys:\n"
        f"```\n"
        f"{{\n"
        f'  "verdict": "pass|degraded|fail",\n'
        f'  "fix_priority": "low|medium|high|none",\n'
        f'  "code_patches": [\n'
        f'    {{"file": "<absolute path>", "hunks": ["<unified diff>"]}}\n'
        f"  ]\n"
        f"}}\n"
        f"```\n"
        f"Reply with the JSON object only — no commentary outside it."
    )


def format_for_claude(bundle: dict) -> dict:
    """Build an Anthropic Messages-API payload.

    The result is the *body* of a POST to ``/v1/messages``: ``model``,
    ``max_tokens``, ``system`` and ``messages``. When the bundle has
    frames, the first user message becomes a multi-content list with
    image blocks interleaved so vision-capable models can correlate the
    behavior critique with the pixels.
    """
    meta = bundle.get("meta", {})
    skill = meta.get("skill", "?")
    ts = meta.get("ts", "?")
    run_dir = Path(meta.get("run_dir", ""))
    summary = bundle.get("eval_summary", {}) or {}
    summary_json = json.dumps(summary, indent=2)[:2000]
    bus_sample = "\n".join(bundle.get("bus_capture_sample", []))
    skill_md_head = bundle.get("skill_meta", {}).get("body_head", "")

    user_text = (
        f"# Claude skill-behavior audit\n\n"
        f"## Skill\n`{skill}` (eval run `{ts}`)\n\n"
        f"## SKILL.md frontmatter\n```yaml\n"
        f"{_frontmatter_block(bundle.get('skill_meta', {}))}\n```\n\n"
        f"## SKILL.md body (head)\n{skill_md_head}\n\n"
        f"## SUCCESS criteria (verbatim)\n"
        f"{bundle.get('success_md','(none)')}\n\n"
        f"## Recent lessons (most recent first)\n"
        f"{_lessons_block(bundle.get('lessons_recent', []))}\n\n"
        f"## Eval report\n{bundle.get('eval_report','(none)')}\n\n"
        f"## Eval summary.json (truncated)\n```json\n{summary_json}\n```\n\n"
        f"## Bus capture sample (head 50 + tail 50)\n```\n{bus_sample}\n```\n\n"
        f"## OUTPUT\n"
        f"Return a single JSON object with exactly these keys:\n"
        f"```\n"
        f"{{\n"
        f'  "verdict": "pass|degraded|fail",\n'
        f'  "root_cause": "<short, specific phrase>",\n'
        f'  "proposed_changes": [\n'
        f'    {{"kind": "code|skill_md|success_md|scenarios",\n'
        f'     "description": "<actionable change>"}}\n'
        f"  ]\n"
        f"}}\n"
        f"```\n"
        f"Reply with the JSON object only — no commentary outside it."
    )

    # If we have frames, attach the first few as image content blocks so
    # vision-capable models can ground the critique. Cap at 4 images to
    # keep payload sizes sane; the shim drops them anyway for the local
    # codex backend (it sees `[image omitted]`), but a real Anthropic
    # upstream will use them.
    frame_paths = bundle.get("frame_paths") or []
    content: Any
    if frame_paths and run_dir.is_dir():
        import base64
        image_blocks: list[dict] = []
        for rel in frame_paths[:4]:
            fp = run_dir / rel
            if not fp.is_file():
                continue
            try:
                raw = fp.read_bytes()
            except OSError:
                continue
            media_type = (
                "image/png" if fp.suffix.lower() == ".png" else "image/jpeg"
            )
            image_blocks.append({
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": media_type,
                    "data": base64.b64encode(raw).decode("ascii"),
                },
            })
        if image_blocks:
            content = [{"type": "text", "text": user_text}, *image_blocks]
        else:
            content = user_text
    else:
        content = user_text

    return {
        "model": _DEFAULT_CLAUDE_MODEL,
        "max_tokens": _DEFAULT_MAX_TOKENS,
        "system": _CLAUDE_SYSTEM,
        "messages": [{"role": "user", "content": content}],
    }


# ----------------------------- submission ----------------------------------

def submit_to_codex(prompt: str) -> dict:
    """POST a Codex-flavored prompt to the OpenAI chat completions endpoint.

    Returns the raw JSON response on success, or a structured
    ``{"error": <class>, "detail": <msg>, "shim_url": <url>}`` record
    when the shim is unreachable / non-2xx. Never raises — callers
    expect a dict so they can ``save_response`` either way.
    """
    url = _shim_url() + "/v1/chat/completions"
    body = {
        "model": _DEFAULT_CODEX_MODEL,
        "max_tokens": _DEFAULT_MAX_TOKENS,
        "messages": [
            {"role": "system", "content": _CODEX_SYSTEM},
            {"role": "user", "content": prompt},
        ],
    }
    try:
        resp = requests.post(url, json=body, timeout=300)
    except requests.RequestException as exc:
        return {
            "error": type(exc).__name__,
            "detail": str(exc),
            "shim_url": url,
        }
    if resp.status_code >= 400:
        return {
            "error": f"HTTP{resp.status_code}",
            "detail": resp.text[:1000],
            "shim_url": url,
        }
    try:
        return resp.json()
    except ValueError as exc:
        return {
            "error": "NonJSONResponse",
            "detail": str(exc),
            "shim_url": url,
            "body_head": resp.text[:500],
        }


def submit_to_claude(payload: dict) -> dict:
    """POST a Claude-flavored payload to the Anthropic Messages endpoint.

    Same contract as :func:`submit_to_codex` — best-effort, returns a
    dict either way.
    """
    url = _shim_url() + "/v1/messages"
    try:
        resp = requests.post(url, json=payload, timeout=300)
    except requests.RequestException as exc:
        return {
            "error": type(exc).__name__,
            "detail": str(exc),
            "shim_url": url,
        }
    if resp.status_code >= 400:
        return {
            "error": f"HTTP{resp.status_code}",
            "detail": resp.text[:1000],
            "shim_url": url,
        }
    try:
        return resp.json()
    except ValueError as exc:
        return {
            "error": "NonJSONResponse",
            "detail": str(exc),
            "shim_url": url,
            "body_head": resp.text[:500],
        }


# ----------------------------- persistence ---------------------------------

def save_response(skill: str, ts: str, target: str, response: dict) -> Path:
    """Persist ``response`` next to the eval run as ``ingest_<target>.json``.

    Creates the run directory if it does not yet exist (so the bundler
    can also be used in a write-only "dry-run" mode where the eval
    layout is scaffolded by the harness on demand). Returns the path
    written, which the CLI echoes for the operator.
    """
    if target not in ("codex", "claude"):
        raise ValueError(f"unknown target: {target!r}")
    run_dir = _skill_eval_root() / skill / ts
    run_dir.mkdir(parents=True, exist_ok=True)
    out_path = run_dir / f"ingest_{target}.json"
    envelope = {
        "skill": skill,
        "ts": ts,
        "target": target,
        "submitted_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "shim_url": _shim_url(),
        "response": response,
    }
    out_path.write_text(
        json.dumps(envelope, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return out_path


def save_bundle(skill: str, ts: str, bundle: dict) -> Path:
    """Persist the assembled ``bundle`` to ``bundle.json`` in the run dir.

    Not in the spec's public-API list, but it's the natural sibling of
    :func:`save_response` and the CLI needs it for the "shim is down,
    keep going" branch. Returns the path written.
    """
    run_dir = _skill_eval_root() / skill / ts
    run_dir.mkdir(parents=True, exist_ok=True)
    out_path = run_dir / "bundle.json"
    out_path.write_text(
        json.dumps(bundle, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return out_path


__all__ = [
    "build_bundle",
    "format_for_codex",
    "format_for_claude",
    "submit_to_codex",
    "submit_to_claude",
    "save_response",
    "save_bundle",
    "iter_recent_runs",
    "latest_ts",
]
