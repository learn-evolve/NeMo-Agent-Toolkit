"""hf_eval_push — push one per-skill eval run to a HuggingFace dataset.

Each invocation bundles:

  - the eval run dir at ``$HARNESS_ROOT/runs/_skill_eval/<skill>/<ts>/``
    (scenario_run.jsonl, bus_capture.jsonl, frames/, report.md, summary.json)
  - the most recent matching rosbag clip under any
    ``$HARNESS_ROOT/runs/*/bag/`` (capped at ``HARNESS_HF_EVAL_BAG_CAP_MB`` MB)
  - a synthesized ``manifest.json`` keyed by ISO-8601 UTC datetime, carrying
    a 2-3 sentence prompt summary plus the lessons.jsonl record appended for
    this run

into a single HF dataset commit at
``hf://datasets/<HARNESS_HF_EVAL_REPO>/<skill>/<ts>/``. The continual-learning
history accumulates on the HF side: each push is a new commit; manifests are
keyed by ts so the dataset can be paginated / replayed deterministically.

Gates honored:
  - ``HARNESS_HF_OFF=1``          hard-disable every HF push
  - ``HARNESS_HF_EVAL_OFF=1``     disable only the eval push
  - missing ``HF_TOKEN``          → skip with reason ``no_token``
  - missing ``huggingface_hub``   → skip with reason ``no_lib``

Even when the push is skipped or HF is unreachable, ``manifest.json`` is
ALWAYS written into the eval dir so a later replay can re-push without
re-running the eval. This module never raises in normal operation; the eval
driver wraps the call in try/except as a belt-and-braces safeguard.

Public API:

    push_eval_run(skill, ts, run_dir, *, repo=None, dry_run=False) -> dict

Returns a status dict so a CLI / hook caller can decide whether to alert on
failures. Status keys: ``status`` (pushed|skipped|failed|dry-run),
``reason``, ``repo_id``, ``path_in_repo``, ``manifest_path``,
``rosbag_clips``, ``files``.

Constraints (per AGENTS.md):
  pep8, stdlib + huggingface_hub + redis + yaml only. All paths via
  ``$HARNESS_ROOT`` / ``$HOME``. Offline-tolerant.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional


HARNESS_ROOT = Path(
    os.environ.get("HARNESS_ROOT") or (Path.home() / ".learning-harness")
)
SKILLS_ROOT = Path(
    os.environ.get("HARNESS_SKILLS_ROOT") or (Path.home() / "skills")
)
RUNS_ROOT = Path(
    os.environ.get("HARNESS_RUNS_ROOT") or (HARNESS_ROOT / "runs")
)
EVAL_RUNS_ROOT = RUNS_ROOT / "_skill_eval"

DEFAULT_REPO = os.environ.get(
    "HARNESS_HF_EVAL_REPO",
    "innate-inc/skill-eval-runs",
)
HF_BRANCH = os.environ.get("HF_BRANCH", "main")
HF_VIS = os.environ.get("HF_VISIBILITY", "private")

# Cap a single rosbag payload bundled into the manifest. HF dataset files
# >100 MB must go through LFS, and we'd rather slice a sample than block
# the eval push pipeline waiting for LFS uploads.
BAG_CAP_MB = float(os.environ.get("HARNESS_HF_EVAL_BAG_CAP_MB", "100"))
BAG_CAP_B = int(BAG_CAP_MB * 1024 * 1024)
BAG_SLICE_SECONDS = float(os.environ.get("HARNESS_HF_EVAL_BAG_SLICE_S", "30"))

# Lookback window for "the bag that goes with this eval" when the summary
# does NOT pin a trial_id. Bags older than this are ignored.
BAG_LOOKBACK_S = float(os.environ.get("HARNESS_HF_EVAL_BAG_LOOKBACK_S", "600"))


# ─────────────────────────────────────────────────────────────── narration ──


def _narrator(skill: str, ts: str):
    """Return a Narration if available, else a stderr-only stub.

    Importing Narration is best-effort — when redis/pylib aren't reachable
    we still want the push to emit to stderr.
    """
    try:  # pragma: no cover - import is environment-dependent
        from harness.narration import Narration  # type: ignore
        return Narration("hf-eval-push", trial_id=f"skill-eval-{skill}-{ts}")
    except Exception:
        class _Stub:
            def say(self, text: str, **fields: Any) -> None:
                extras = " ".join(f"{k}={v}" for k, v in fields.items())
                print(
                    f"[hf-eval-push] {text} {extras}".rstrip(),
                    file=sys.stderr,
                    flush=True,
                )

            def metric(self, name: str, value: float, **_fields: Any) -> None:
                print(
                    f"[hf-eval-push] metric {name}={value}",
                    file=sys.stderr,
                    flush=True,
                )
        return _Stub()


# ─────────────────────────────────────────────────────────────── gating ────


def _check_gates() -> Optional[str]:
    """Return reason to skip the upload, or None to proceed.

    Manifest writing happens regardless — only the network call is gated.
    """
    if os.environ.get("HARNESS_HF_OFF") == "1":
        return "HARNESS_HF_OFF"
    if os.environ.get("HARNESS_HF_EVAL_OFF") == "1":
        return "HARNESS_HF_EVAL_OFF"
    if not _read_token():
        return "no_token"
    try:
        import huggingface_hub  # noqa: F401
    except ImportError:
        return "no_lib"
    return None


def _read_token() -> str:
    """Resolve the HF token.

    Sources, in order:
      1. ``HF_TOKEN`` env var
      2. ``$HARNESS_HF_TOKEN_FILE`` (relative to ``$HARNESS_ROOT``) or absolute
      3. ``~/.cache/huggingface/token`` (the canonical hub cache)
      4. ``$HARNESS_ROOT/state/secrets/hf.txt`` (legacy harness convention)
    """
    tok = os.environ.get("HF_TOKEN", "").strip()
    if tok:
        return tok
    cfg = os.environ.get("HARNESS_HF_TOKEN_FILE", "").strip()
    if cfg:
        p = Path(cfg)
        if not p.is_absolute():
            p = HARNESS_ROOT / cfg
        try:
            text = p.read_text(encoding="utf-8").strip()
            if text:
                return text
        except OSError:
            pass
    cache = Path.home() / ".cache" / "huggingface" / "token"
    if cache.is_file():
        try:
            text = cache.read_text(encoding="utf-8").strip()
            if text:
                return text
        except OSError:
            pass
    legacy = HARNESS_ROOT / "state" / "secrets" / "hf.txt"
    if legacy.is_file():
        try:
            return legacy.read_text(encoding="utf-8").strip()
        except OSError:
            pass
    return ""


# ─────────────────────────────────────────────────────────────── git heads ─


def _git_short_sha(repo_dir: Path) -> Optional[str]:
    """Return the short SHA at ``repo_dir`` HEAD, or None if not a git repo."""
    if not (repo_dir / ".git").exists():
        return None
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(repo_dir),
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    sha = (out.stdout or "").strip()
    return sha or None


# ─────────────────────────────────────────────────────────── summarization -


def _prompt_summary_from_report(report_md: Path, summary: Mapping[str, Any]) -> str:
    """Derive a 2-3 sentence prompt summary.

    Strategy:
      1. If summary['lessons_record']['summary'] is non-empty, use that —
         it's already shaped as 2-3 sentences by ``skill_eval``.
      2. Otherwise, fall back to the first non-empty narrative paragraph
         of report.md (skipping the YAML front-matter and the H1).
      3. Otherwise, synthesize a one-line summary from the overall verdict.
    """
    lessons = summary.get("lessons_record") or {}
    s = str(lessons.get("summary") or "").strip()
    if s:
        return _truncate_sentences(s, max_sentences=3)

    if report_md.is_file():
        try:
            text = report_md.read_text(encoding="utf-8")
        except OSError:
            text = ""
        # Strip YAML front-matter (delimited by --- ... ---) and skip headings.
        text = re.sub(r"^---\n.*?\n---\n?", "", text, count=1, flags=re.DOTALL)
        for raw in text.split("\n\n"):
            para = raw.strip()
            if not para:
                continue
            if para.startswith("#") or para.startswith("```"):
                continue
            return _truncate_sentences(para, max_sentences=3)

    overall = summary.get("overall") or {}
    target = summary.get("target", "?")
    return (
        f"Per-skill eval for {target} produced "
        f"{overall.get('outcome', 'UNKNOWN')} "
        f"(score {overall.get('score_0_100', 0)}/100)."
    )


def _truncate_sentences(text: str, *, max_sentences: int) -> str:
    """Return at most ``max_sentences`` sentences from ``text``."""
    # Cheap sentence splitter — good enough for prompt summaries.
    parts = re.split(r"(?<=[\.\!\?])\s+", text.strip())
    parts = [p for p in parts if p]
    out = " ".join(parts[:max_sentences]).strip()
    if len(out) > 1200:
        out = out[:1200].rsplit(" ", 1)[0] + "…"
    return out


# ─────────────────────────────────────────────────────────── bag discovery -


def _summary_trial_id(summary: Mapping[str, Any]) -> Optional[str]:
    """Pull a trial_id off the eval summary if present."""
    lessons = summary.get("lessons_record") or {}
    tid = lessons.get("trial_id")
    if isinstance(tid, str) and tid:
        return tid
    return None


def _eval_wallclock_window(summary: Mapping[str, Any]) -> tuple[float, float]:
    """Return (t0, t1) covering every scenario in the run.

    Falls back to ``(now-BAG_LOOKBACK_S, now)`` if scenario records are
    missing/malformed.
    """
    scenarios = summary.get("scenarios") or []
    begins: List[float] = []
    ends: List[float] = []
    for s in scenarios:
        if not isinstance(s, Mapping):
            continue
        try:
            begins.append(float(s.get("ts_begin")))
        except (TypeError, ValueError):
            pass
        try:
            ends.append(float(s.get("ts_end")))
        except (TypeError, ValueError):
            pass
    if begins and ends:
        return min(begins), max(ends)
    now = time.time()
    return now - BAG_LOOKBACK_S, now


def _find_bag_dir(summary: Mapping[str, Any]) -> Optional[Path]:
    """Locate the rosbag dir associated with this eval, or None.

    Priority order:
      1. If the eval pinned a trial_id, look for
         ``runs/<exp>/trials/<trial_id>/bag/bag.READY``.
      2. Otherwise pick the most recent ``bag/bag.READY`` under runs/ whose
         mtime is within the eval's wall-clock window.
    """
    tid = _summary_trial_id(summary)
    if tid:
        for ready in RUNS_ROOT.rglob(f"trials/{tid}/bag/bag.READY"):
            return ready.parent
        # Some skills/tests may put trials directly under runs/<trial_id>/bag/.
        for ready in RUNS_ROOT.rglob(f"{tid}/bag/bag.READY"):
            return ready.parent

    # Wallclock fallback: pick the newest READY in the window.
    t0, t1 = _eval_wallclock_window(summary)
    # Allow a generous +/- pad on either side so bag stops that occur
    # slightly after the last scenario still get picked up.
    pad = 60.0
    candidates: List[tuple[float, Path]] = []
    try:
        for ready in RUNS_ROOT.rglob("bag/bag.READY"):
            try:
                mtime = ready.stat().st_mtime
            except OSError:
                continue
            if (t0 - pad) <= mtime <= (t1 + pad):
                candidates.append((mtime, ready.parent))
    except OSError:
        return None
    if not candidates:
        return None
    candidates.sort(reverse=True)
    return candidates[0][1]


def _dir_size_bytes(d: Path) -> int:
    total = 0
    for p in d.rglob("*"):
        try:
            if p.is_file():
                total += p.stat().st_size
        except OSError:
            continue
    return total


def _stage_bag(src_bag_dir: Path, dst_root: Path, nar) -> List[str]:
    """Copy (or sample) the rosbag clip into ``dst_root/rosbag/``.

    Returns the list of dataset-relative paths that were staged.

    Strategy:
      - if the bag fits under BAG_CAP_B, copy the whole directory.
      - otherwise, copy ``metadata.yaml`` + ``bag.READY`` plus the FIRST
        ``.db3`` (or ``.mcap``) file truncated to BAG_CAP_B, and log a
        warning. ``ros2 bag convert`` slicing is intentionally avoided here:
        the eval pipeline must not block on ROS2 environment setup, and the
        truncated sample is enough for VLM-side context.
    """
    dst = dst_root / "rosbag"
    dst.mkdir(parents=True, exist_ok=True)
    staged: List[str] = []
    size = _dir_size_bytes(src_bag_dir)
    if size == 0:
        nar.say("bag.empty", src=str(src_bag_dir))
        return staged

    if size <= BAG_CAP_B:
        for p in sorted(src_bag_dir.rglob("*")):
            if not p.is_file():
                continue
            rel = p.relative_to(src_bag_dir)
            out_path = dst / rel
            out_path.parent.mkdir(parents=True, exist_ok=True)
            try:
                shutil.copyfile(p, out_path)
                staged.append(str(Path("rosbag") / rel))
            except OSError as exc:
                nar.say("bag.copy_failed", path=str(rel), error=str(exc))
        nar.metric("hf_eval.bag_size_b", float(size))
        return staged

    nar.say(
        "bag.over_cap",
        bytes=size,
        cap_bytes=BAG_CAP_B,
        cap_mb=BAG_CAP_MB,
        strategy="truncate_first_chunk",
    )
    # Always include the small metadata files unconditionally.
    for name in ("metadata.yaml", "bag.READY"):
        for src in src_bag_dir.rglob(name):
            try:
                shutil.copyfile(src, dst / name)
                staged.append(str(Path("rosbag") / name))
                break
            except OSError:
                continue
    # Pick the first storage chunk and truncate.
    chunk_candidates = sorted(
        [p for p in src_bag_dir.rglob("*")
         if p.is_file() and p.suffix in (".db3", ".mcap")],
        key=lambda p: p.stat().st_size,
    )
    if chunk_candidates:
        src = chunk_candidates[0]
        out_path = dst / (src.name + ".truncated")
        try:
            with src.open("rb") as ih, out_path.open("wb") as oh:
                remaining = BAG_CAP_B
                while remaining > 0:
                    buf = ih.read(min(1 << 20, remaining))
                    if not buf:
                        break
                    oh.write(buf)
                    remaining -= len(buf)
            staged.append(str(Path("rosbag") / out_path.name))
            nar.say("bag.truncated", file=src.name, kept_b=BAG_CAP_B)
        except OSError as exc:
            nar.say("bag.truncate_failed", error=str(exc))
    # Drop a sentinel so consumers know this push has a sampled bag.
    sentinel = dst / "TRUNCATED.txt"
    sentinel.write_text(
        f"Original bag size: {size} bytes\n"
        f"Cap: {BAG_CAP_B} bytes ({BAG_CAP_MB} MB)\n"
        f"Sliced via byte-truncation; not a valid rosbag2 — sample only.\n",
        encoding="utf-8",
    )
    staged.append("rosbag/TRUNCATED.txt")
    return staged


# ─────────────────────────────────────────────────────────── upload helper -


def _upload(folder: Path, repo_id: str, path_in_repo: str,
            commit_message: str) -> dict:
    from huggingface_hub import HfApi, upload_folder  # type: ignore
    token = _read_token()
    api = HfApi(token=token)
    api.create_repo(
        repo_id, repo_type="dataset",
        private=(HF_VIS != "public"), exist_ok=True,
    )
    res = upload_folder(
        folder_path=str(folder),
        repo_id=repo_id,
        repo_type="dataset",
        commit_message=commit_message,
        path_in_repo=path_in_repo,
        token=token,
        revision=HF_BRANCH,
    )
    return {
        "commit_url": getattr(res, "commit_url", None) or str(res),
        "repo_id": repo_id,
        "path_in_repo": path_in_repo,
    }


def _manifest_already_pushed(repo_id: str, path_in_repo: str) -> bool:
    """Return True iff the dataset already carries this run's manifest.json."""
    try:
        from huggingface_hub import HfApi  # type: ignore
    except ImportError:
        return False
    token = _read_token()
    if not token:
        return False
    try:
        api = HfApi(token=token)
        files = api.list_repo_files(repo_id=repo_id, repo_type="dataset",
                                    revision=HF_BRANCH)
    except Exception:
        return False
    needle = f"{path_in_repo}/manifest.json".lstrip("/")
    return any(f == needle for f in files)


# ─────────────────────────────────────────────────────────── manifest IO ──


def _iso_from_ts_dir(ts: str) -> str:
    """Convert a ts dir like ``20260523T030226Z`` to ``2026-05-23T03:02:26Z``.

    Falls back to ``now()`` if the input doesn't parse.
    """
    try:
        dt = datetime.strptime(ts, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        return dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError):
        return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _ts_unix(ts: str) -> int:
    try:
        dt = datetime.strptime(ts, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        return int(dt.timestamp())
    except (TypeError, ValueError):
        return int(time.time())


def _count_lines(path: Path) -> int:
    if not path.is_file():
        return 0
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            return sum(1 for ln in fh if ln.strip())
    except OSError:
        return 0


def _count_frames(frames_dir: Path) -> int:
    if not frames_dir.is_dir():
        return 0
    try:
        return sum(1 for p in frames_dir.iterdir()
                   if p.is_file() and p.suffix.lower() in (".jpg", ".jpeg", ".png"))
    except OSError:
        return 0


def build_manifest(skill: str, ts: str, run_dir: Path,
                   *, rosbag_clips: List[str]) -> Dict[str, Any]:
    """Construct the manifest dict for one eval run.

    Reads ``summary.json`` + ``report.md`` from ``run_dir`` to fill out the
    contents. The manifest matches
    ``contracts/hf_eval_manifest.schema.json``.
    """
    summary_path = run_dir / "summary.json"
    summary: Dict[str, Any] = {}
    if summary_path.is_file():
        try:
            summary = json.loads(summary_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            summary = {}

    overall = summary.get("overall") or {}
    outcome = str(overall.get("outcome") or "UNKNOWN")
    if outcome not in ("PASS", "DEGRADED", "FAIL"):
        outcome = "FAIL"
    try:
        score = int(overall.get("score_0_100") or 0)
    except (TypeError, ValueError):
        score = 0
    failure_mode = overall.get("failure_mode")
    if not failure_mode:
        failure_mode = None

    report_md = run_dir / "report.md"
    prompt_summary = _prompt_summary_from_report(report_md, summary)

    scenarios = summary.get("scenarios") or []
    bus_msg_count = _count_lines(run_dir / "bus_capture.jsonl")
    frame_count = _count_frames(run_dir / "frames")

    return {
        "skill":          skill,
        "ts_iso":         _iso_from_ts_dir(ts),
        "ts_unix":        _ts_unix(ts),
        "harness_head":   _git_short_sha(HARNESS_ROOT),
        "skills_head":    _git_short_sha(SKILLS_ROOT),
        "prompt_summary": prompt_summary,
        "outcome":        outcome,
        "score":          int(max(0, min(100, score))),
        "failure_mode":   failure_mode,
        "scenario_count": int(len(scenarios)),
        "bus_msg_count":  int(bus_msg_count),
        "frame_count":    int(frame_count),
        "rosbag_clips":   list(rosbag_clips),
        "lessons_record": dict(summary.get("lessons_record") or {}),
    }


# ─────────────────────────────────────────────────────────── stage builder -


def _stage_files(run_dir: Path, bag_dir: Optional[Path], nar) -> tuple[Path, List[str]]:
    """Build a staging dir layout matching what we'll upload.

    Returns ``(stage_root, rosbag_clip_paths)``. The staging dir is
    ``run_dir`` itself: HuggingFace's upload_folder copies relative paths,
    so we just sit the rosbag/ subdir next to the eval artifacts and let
    the existing layout flow through. Eval frames/bus_capture/report/etc.
    are already in place.
    """
    rosbag_clips: List[str] = []
    if bag_dir is not None and bag_dir.is_dir():
        rosbag_clips = _stage_bag(bag_dir, run_dir, nar)
    return run_dir, rosbag_clips


def _scrub_stage(run_dir: Path) -> None:
    """Remove the staged rosbag/ subdir after a successful upload.

    We never want to leak the bag copy back into the eval run dir on disk —
    it inflates local storage with redundant data. The original lives under
    ``runs/<trial>/bag/`` regardless.
    """
    bag_copy = run_dir / "rosbag"
    if bag_copy.is_dir():
        try:
            shutil.rmtree(bag_copy)
        except OSError:
            pass


# ─────────────────────────────────────────────────────────── public entry ──


def push_eval_run(skill: str, ts: str, run_dir: Path,
                  *, repo: Optional[str] = None,
                  dry_run: bool = False) -> dict:
    """Bundle + upload one eval run to the configured HF dataset.

    Args:
      skill:    name of the target skill (matches ``~/skills/<skill>/``).
      ts:       the eval run's timestamp directory name (``YYYYmmddTHHMMSSZ``).
      run_dir:  ``runs/_skill_eval/<skill>/<ts>/``.
      repo:     override the target repo_id (default: ``HARNESS_HF_EVAL_REPO``
                or ``innate-inc/skill-eval-runs``).
      dry_run:  if True, write manifest + stage rosbag but skip the network.

    Returns a status dict.
    """
    run_dir = Path(run_dir)
    nar = _narrator(skill, ts)

    if not run_dir.is_dir():
        nar.say("push.skipped", reason="run_dir_missing", run_dir=str(run_dir))
        return {
            "status": "skipped",
            "reason": "run_dir_missing",
            "run_dir": str(run_dir),
        }

    # Step 1: locate the bag (if any) and stage it. This must happen even on
    # gated/dry-run pushes because the manifest references the rosbag clips.
    summary_path = run_dir / "summary.json"
    summary: Dict[str, Any] = {}
    if summary_path.is_file():
        try:
            summary = json.loads(summary_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            summary = {}

    bag_dir = _find_bag_dir(summary)
    stage_root, rosbag_clips = _stage_files(run_dir, bag_dir, nar)

    # Step 2: build + write the manifest. ALWAYS happens regardless of gates.
    manifest = build_manifest(skill, ts, run_dir, rosbag_clips=rosbag_clips)
    manifest_path = run_dir / "manifest.json"
    try:
        manifest_path.write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False, sort_keys=False),
            encoding="utf-8",
        )
    except OSError as exc:
        _scrub_stage(run_dir)
        nar.say("manifest.write_failed", error=str(exc))
        return {
            "status": "failed",
            "reason": "manifest_write_failed",
            "error": str(exc),
            "run_dir": str(run_dir),
        }

    repo_id = repo or DEFAULT_REPO
    path_in_repo = f"{skill}/{ts}"
    files_planned = _planned_files(run_dir, rosbag_clips)

    # Step 3: dry-run short-circuit. Manifest + staging already written.
    if dry_run:
        nar.say("push.dry_run", repo=repo_id, path=path_in_repo,
                files=len(files_planned))
        # In dry-run we DO NOT scrub the staged bag — the caller wants to
        # inspect what would have been uploaded.
        return {
            "status": "dry-run",
            "repo_id": repo_id,
            "path_in_repo": path_in_repo,
            "manifest_path": str(manifest_path),
            "rosbag_clips": rosbag_clips,
            "files": files_planned,
        }

    # Step 4: gating. If gated, write manifest but skip the network.
    reason = _check_gates()
    if reason:
        _scrub_stage(run_dir)
        nar.say("push.skipped", reason=reason, repo=repo_id)
        return {
            "status": "skipped",
            "reason": reason,
            "repo_id": repo_id,
            "path_in_repo": path_in_repo,
            "manifest_path": str(manifest_path),
            "rosbag_clips": rosbag_clips,
        }

    # Step 5: idempotency check. If the dataset already has this run's
    # manifest.json, skip.
    if _manifest_already_pushed(repo_id, path_in_repo):
        _scrub_stage(run_dir)
        nar.say("push.idempotent_skip", repo=repo_id, path=path_in_repo)
        return {
            "status": "skipped",
            "reason": "already_pushed",
            "repo_id": repo_id,
            "path_in_repo": path_in_repo,
            "manifest_path": str(manifest_path),
            "rosbag_clips": rosbag_clips,
        }

    # Step 6: actual upload.
    commit_message = f"skill-eval {skill} @ {ts}"
    t0 = time.time()
    try:
        res = _upload(stage_root, repo_id, path_in_repo, commit_message)
    except Exception as exc:  # network / auth / quota errors
        _scrub_stage(run_dir)
        nar.say("push.failed", repo=repo_id, error=f"{type(exc).__name__}: {exc}")
        return {
            "status": "failed",
            "reason": "upload_error",
            "error": str(exc),
            "repo_id": repo_id,
            "path_in_repo": path_in_repo,
            "manifest_path": str(manifest_path),
            "rosbag_clips": rosbag_clips,
        }
    elapsed = time.time() - t0

    _scrub_stage(run_dir)
    nar.metric("hf_eval.upload_elapsed_s", elapsed)
    nar.say("push.pushed", repo=repo_id, path=path_in_repo,
            elapsed_s=round(elapsed, 3))
    return {
        "status": "pushed",
        **res,
        "manifest_path": str(manifest_path),
        "rosbag_clips": rosbag_clips,
        "elapsed_s": round(elapsed, 3),
    }


def _planned_files(run_dir: Path, rosbag_clips: List[str]) -> List[str]:
    """List the files that would be uploaded (paths relative to dataset root).

    Useful for dry-runs + the CLI trace. Each entry is the file's path
    underneath ``<skill>/<ts>/``.
    """
    out: List[str] = []
    keep_names = {
        "manifest.json", "summary.json", "report.md",
        "scenario_run.jsonl", "bus_capture.jsonl", "evt_log_slice.jsonl",
    }
    for name in sorted(keep_names):
        p = run_dir / name
        if p.is_file():
            out.append(name)
    frames_dir = run_dir / "frames"
    if frames_dir.is_dir():
        for p in sorted(frames_dir.iterdir()):
            if p.is_file():
                out.append(f"frames/{p.name}")
    for rel in rosbag_clips:
        out.append(rel)
    return out


# ─────────────────────────────────────────────────────────────── CLI ──────


def _build_argparser():
    import argparse
    ap = argparse.ArgumentParser(
        prog="hf_eval_push",
        description="Push one per-skill eval run to the HF dataset.",
    )
    ap.add_argument("skill",
                    help="skill name under ~/skills/")
    ap.add_argument("--ts", default=None,
                    help="timestamp dir under runs/_skill_eval/<skill>/; "
                         "defaults to the most recent.")
    ap.add_argument("--run-dir", default=None,
                    help="override run dir path (skips skill/ts resolution).")
    ap.add_argument("--repo", default=None,
                    help=f"target HF dataset id; default {DEFAULT_REPO!r}")
    ap.add_argument("--dry-run", action="store_true",
                    help="write manifest + stage bag but skip the network.")
    ap.add_argument("--no-bag", action="store_true",
                    help="never bundle a rosbag clip with this push.")
    return ap


def _resolve_run_dir(skill: str, ts: Optional[str],
                     run_dir_override: Optional[str]) -> tuple[str, Path]:
    if run_dir_override:
        rd = Path(run_dir_override).resolve()
        if not ts:
            ts = rd.name
        return ts, rd
    base = EVAL_RUNS_ROOT / skill
    if not base.is_dir():
        raise SystemExit(f"hf_eval_push: no eval runs under {base}")
    if ts:
        return ts, base / ts
    # Pick the most recent ts.
    candidates = sorted(
        [p for p in base.iterdir() if p.is_dir()],
        key=lambda p: p.name,
    )
    if not candidates:
        raise SystemExit(f"hf_eval_push: no ts dirs under {base}")
    return candidates[-1].name, candidates[-1]


def main(argv: Optional[List[str]] = None) -> int:
    ap = _build_argparser()
    args = ap.parse_args(argv if argv is not None else sys.argv[1:])
    ts, run_dir = _resolve_run_dir(args.skill, args.ts, args.run_dir)

    # --no-bag is implemented by temporarily redirecting bag discovery to
    # an empty dir for this invocation. We do this by setting a sentinel
    # env var that _find_bag_dir respects through a wrapper.
    if args.no_bag:
        os.environ["HARNESS_HF_EVAL_NOBAG"] = "1"

    res = push_eval_run(args.skill, ts, run_dir,
                        repo=args.repo, dry_run=args.dry_run)
    print(json.dumps(res, indent=2, default=str))
    if res.get("status") == "failed":
        return 2
    return 0


# Honour HARNESS_HF_EVAL_NOBAG by short-circuiting bag discovery.
_real_find_bag_dir = _find_bag_dir


def _find_bag_dir_gated(summary: Mapping[str, Any]) -> Optional[Path]:
    if os.environ.get("HARNESS_HF_EVAL_NOBAG") == "1":
        return None
    return _real_find_bag_dir(summary)


_find_bag_dir = _find_bag_dir_gated  # type: ignore[assignment]


__all__ = [
    "push_eval_run",
    "build_manifest",
    "DEFAULT_REPO",
]


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
