#!/usr/bin/env python3
"""hf_push — unified HuggingFace push utility for the learning harness.

Five push targets:

  trial       one trial dir  (runs/exp-<exp_id>/trials/<trial_id>/)
              → hf://datasets/<ns>/skill-<skill>-episodes/exp-<exp_id>/<trial_id>/

  skill       one skill repo (~/skills/<name>/), including versions/ and leaderboard.jsonl
              → hf://datasets/<ns>/skill-<name>/

  experiment  one experiment dir (runs/exp-<exp_id>/) — bundles every trial plus the plan
              → hf://datasets/<ns>/exp-<exp_id>/

  messages    central LLM message dir (state/messages/<exp_id>/)
              → hf://datasets/<ns>/messages-<exp_id>/

  eval        one per-skill eval run (runs/_skill_eval/<skill>/<ts>/)
              → hf://datasets/<HARNESS_HF_EVAL_REPO>/<skill>/<ts>/
              Bundles manifest.json + report.md + summary.json + rosbag clip
              (if any) so the continual-learning history accumulates on HF.

The `trial` mode reproduces what ~/skills/episode-close used to do inline,
so episode-close can shell out here instead of duplicating the upload code.

All modes:
  - opt out via HARNESS_HF_OFF=1
  - need HF_TOKEN; missing → skip with reason=no_token
  - need huggingface_hub installed; missing → skip with reason=no_lib
  - publish an evt.log on the bus so log-stream records the push outcome

Env knobs (all optional):
  HF_NAMESPACE         default: innate-inc
  HF_VISIBILITY        default: private  (one of public|private)
  HF_REPO_OVERRIDE     if set, override the computed repo_id verbatim
  HF_BRANCH            commit branch; default: main
  HARNESS_REDIS_URL    default: redis://127.0.0.1:6379/0
  HARNESS_RUNS_ROOT    default: $HARNESS_ROOT/runs
  HARNESS_SKILLS_ROOT  default: ~/skills
  HARNESS_MESSAGES_ROOT default: $HARNESS_ROOT/state/messages
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Optional


HARNESS_ROOT = Path(os.environ.get("HARNESS_ROOT", Path.home() / ".learning-harness"))
RUNS_ROOT    = Path(os.environ.get("HARNESS_RUNS_ROOT", HARNESS_ROOT / "runs"))
SKILLS_ROOT  = Path(os.environ.get("HARNESS_SKILLS_ROOT", Path.home() / "skills"))
MSGS_ROOT    = Path(os.environ.get("HARNESS_MESSAGES_ROOT",
                                   HARNESS_ROOT / "state" / "messages"))
REDIS_URL    = os.environ.get("HARNESS_REDIS_URL", "redis://127.0.0.1:6379/0")
HF_NS        = os.environ.get("HF_NAMESPACE", "innate-inc")
HF_VIS       = os.environ.get("HF_VISIBILITY", "private")
HF_BRANCH    = os.environ.get("HF_BRANCH", "main")


# ── bus emission (best-effort; never fail the push because of a bus hiccup) ──

def _emit(event: str, *, data: dict, exp_id: Optional[str] = None,
          trial_id: Optional[str] = None) -> None:
    try:
        import redis  # type: ignore[import-not-found]
        r = redis.Redis.from_url(REDIS_URL, decode_responses=True)
        entry = {
            "ts": time.time(), "tier": "low", "agent": "hf-push",
            "event": event, "trial_id": trial_id, "exp_id": exp_id,
            "trace_id": None, "data": data,
        }
        r.publish("evt.log", json.dumps(entry, separators=(",", ":")))
    except Exception:
        pass


# ── gating: shared by every subcommand ───────────────────────────────────────

def _check_gates() -> Optional[str]:
    """Return reason to skip, or None to proceed."""
    if os.environ.get("HARNESS_HF_OFF") == "1":
        return "HARNESS_HF_OFF"
    if not os.environ.get("HF_TOKEN"):
        return "no_token"
    try:
        import huggingface_hub  # noqa: F401
    except ImportError:
        return "no_lib"
    return None


def _read_token() -> str:
    # Prefer HF_TOKEN env; fall back to state/secrets/hf.txt for parity with
    # the existing harness conventions.
    tok = os.environ.get("HF_TOKEN", "").strip()
    if tok:
        return tok
    p = HARNESS_ROOT / "state" / "secrets" / "hf.txt"
    if p.exists():
        return p.read_text().strip()
    return ""


def _upload(folder: Path, repo_id: str, *, repo_type: str,
            commit_message: str, path_in_repo: str) -> dict:
    from huggingface_hub import HfApi, upload_folder  # type: ignore[import-not-found]
    token = _read_token()
    api = HfApi(token=token)
    # Ensure repo exists. private/public taken from HF_VIS.
    api.create_repo(repo_id, repo_type=repo_type,
                    private=(HF_VIS != "public"), exist_ok=True)
    res = upload_folder(
        folder_path=str(folder),
        repo_id=repo_id,
        repo_type=repo_type,
        commit_message=commit_message,
        path_in_repo=path_in_repo,
        token=token,
        revision=HF_BRANCH,
    )
    return {"commit_url": getattr(res, "commit_url", None) or str(res),
            "repo_id": repo_id, "path_in_repo": path_in_repo}


# ── trial: one trial dir ─────────────────────────────────────────────────────

def _skill_name_for(trial_dir: Path) -> str:
    tj = trial_dir / "trial.json"
    if tj.exists():
        try:
            spec = json.loads(tj.read_text()).get("spec") or {}
            return spec.get("skill") or "unknown"
        except (OSError, json.JSONDecodeError):
            pass
    return "unknown"


def push_trial(trial_dir: Path) -> int:
    if not trial_dir.exists():
        _emit("hf.push.skipped", data={"target": "trial",
              "trial_dir": str(trial_dir), "reason": "trial_dir_missing"})
        print(json.dumps({"status": "skipped", "reason": "trial_dir_missing"}))
        return 1
    reason = _check_gates()
    exp_id = trial_dir.parent.parent.name.removeprefix("exp-")
    trial_id = trial_dir.name
    if reason:
        _emit("hf.push.skipped", trial_id=trial_id, exp_id=exp_id,
              data={"target": "trial", "trial_dir": str(trial_dir), "reason": reason})
        print(json.dumps({"status": "skipped", "reason": reason}))
        return 0
    skill = _skill_name_for(trial_dir)
    repo_id = os.environ.get("HF_REPO_OVERRIDE") or f"{HF_NS}/skill-{skill}-episodes"
    _emit("hf.push.start", trial_id=trial_id, exp_id=exp_id,
          data={"target": "trial", "trial_dir": str(trial_dir), "repo_id": repo_id})
    try:
        res = _upload(trial_dir, repo_id, repo_type="dataset",
                      commit_message=f"exp-{exp_id} trial-{trial_id}",
                      path_in_repo=f"exp-{exp_id}/{trial_id}")
        _emit("hf.pushed", trial_id=trial_id, exp_id=exp_id,
              data={"target": "trial", **res})
        print(json.dumps({"status": "pushed", **res}))
        return 0
    except Exception as exc:
        _emit("hf.push.failed", trial_id=trial_id, exp_id=exp_id,
              data={"target": "trial", "trial_dir": str(trial_dir),
                    "error": str(exc)})
        print(json.dumps({"status": "failed", "error": str(exc)}),
              file=sys.stderr)
        return 2


# ── skill: one skill repo (versions, leaderboard, prompts, code) ─────────────

def push_skill(name: str) -> int:
    folder = SKILLS_ROOT / name
    if not folder.exists():
        print(json.dumps({"status": "skipped", "reason": "skill_dir_missing",
                          "skill": name}))
        return 1
    reason = _check_gates()
    if reason:
        _emit("hf.push.skipped", data={"target": "skill", "skill": name, "reason": reason})
        print(json.dumps({"status": "skipped", "reason": reason}))
        return 0
    repo_id = os.environ.get("HF_REPO_OVERRIDE") or f"{HF_NS}/skill-{name}"
    _emit("hf.push.start", data={"target": "skill", "skill": name, "repo_id": repo_id})
    try:
        res = _upload(folder, repo_id, repo_type="dataset",
                      commit_message=f"skill-{name} snapshot {int(time.time())}",
                      path_in_repo="")
        _emit("hf.pushed", data={"target": "skill", "skill": name, **res})
        print(json.dumps({"status": "pushed", **res}))
        return 0
    except Exception as exc:
        _emit("hf.push.failed", data={"target": "skill", "skill": name,
                                      "error": str(exc)})
        print(json.dumps({"status": "failed", "error": str(exc)}),
              file=sys.stderr)
        return 2


# ── experiment: one exp_id (every trial + plan) ──────────────────────────────

def push_experiment(exp_id: str) -> int:
    folder = RUNS_ROOT / f"exp-{exp_id}"
    if not folder.exists():
        print(json.dumps({"status": "skipped", "reason": "exp_dir_missing",
                          "exp_id": exp_id}))
        return 1
    reason = _check_gates()
    if reason:
        _emit("hf.push.skipped", exp_id=exp_id,
              data={"target": "experiment", "reason": reason})
        print(json.dumps({"status": "skipped", "reason": reason}))
        return 0
    repo_id = os.environ.get("HF_REPO_OVERRIDE") or f"{HF_NS}/exp-{exp_id}"
    # Include the plan file from runs/plans/<exp_id>.json if present.
    plan_src = RUNS_ROOT / "plans" / f"{exp_id}.json"
    if plan_src.exists():
        (folder / "plan.json").write_bytes(plan_src.read_bytes())
    _emit("hf.push.start", exp_id=exp_id,
          data={"target": "experiment", "exp_id": exp_id, "repo_id": repo_id})
    try:
        res = _upload(folder, repo_id, repo_type="dataset",
                      commit_message=f"exp-{exp_id} snapshot {int(time.time())}",
                      path_in_repo="")
        _emit("hf.pushed", exp_id=exp_id, data={"target": "experiment", **res})
        print(json.dumps({"status": "pushed", **res}))
        return 0
    except Exception as exc:
        _emit("hf.push.failed", exp_id=exp_id,
              data={"target": "experiment", "error": str(exc)})
        print(json.dumps({"status": "failed", "error": str(exc)}),
              file=sys.stderr)
        return 2


# ── messages: central LLM message dir for one experiment ─────────────────────

def push_messages(exp_id: str) -> int:
    folder = MSGS_ROOT / exp_id
    if not folder.exists():
        print(json.dumps({"status": "skipped", "reason": "messages_dir_missing",
                          "exp_id": exp_id}))
        return 1
    reason = _check_gates()
    if reason:
        _emit("hf.push.skipped", exp_id=exp_id,
              data={"target": "messages", "reason": reason})
        print(json.dumps({"status": "skipped", "reason": reason}))
        return 0
    repo_id = os.environ.get("HF_REPO_OVERRIDE") or f"{HF_NS}/messages-{exp_id}"
    _emit("hf.push.start", exp_id=exp_id,
          data={"target": "messages", "repo_id": repo_id})
    try:
        res = _upload(folder, repo_id, repo_type="dataset",
                      commit_message=f"messages-{exp_id} snapshot {int(time.time())}",
                      path_in_repo="")
        _emit("hf.pushed", exp_id=exp_id, data={"target": "messages", **res})
        print(json.dumps({"status": "pushed", **res}))
        return 0
    except Exception as exc:
        _emit("hf.push.failed", exp_id=exp_id,
              data={"target": "messages", "error": str(exc)})
        print(json.dumps({"status": "failed", "error": str(exc)}),
              file=sys.stderr)
        return 2


# ── eval: one per-skill eval run ─────────────────────────────────────────────

def push_eval(skill: str, *, ts: Optional[str] = None,
              run_dir: Optional[str] = None,
              repo: Optional[str] = None,
              dry_run: bool = False,
              no_bag: bool = False) -> int:
    """Push one per-skill eval run. Thin wrapper over `hf_eval_push.push_eval_run`.

    Resolution: if `run_dir` is given, use it verbatim. Else use
    `runs/_skill_eval/<skill>/<ts>/`. If `ts` is absent, pick the most
    recent ts under that skill.
    """
    # Ensure pylib is importable (the harness env sources it; subprocess
    # callers may not).
    pylib = str(HARNESS_ROOT / "pylib")
    if pylib not in sys.path:
        sys.path.insert(0, pylib)
    try:
        from harness import hf_eval_push  # type: ignore
    except ImportError as exc:
        _emit("hf.push.failed", data={"target": "eval", "skill": skill,
                                      "error": f"import: {exc}"})
        print(json.dumps({"status": "failed",
                          "error": f"hf_eval_push not importable: {exc}"}),
              file=sys.stderr)
        return 2

    # Resolve the run dir.
    if run_dir:
        rd = Path(run_dir).resolve()
        if ts is None:
            ts = rd.name
    else:
        base = Path(os.environ.get("HARNESS_RUNS_ROOT",
                                   HARNESS_ROOT / "runs")) / "_skill_eval" / skill
        if not base.is_dir():
            print(json.dumps({"status": "skipped",
                              "reason": "no_eval_runs",
                              "skill": skill, "base": str(base)}))
            return 1
        if ts:
            rd = base / ts
        else:
            tss = sorted([p.name for p in base.iterdir() if p.is_dir()])
            if not tss:
                print(json.dumps({"status": "skipped",
                                  "reason": "no_ts_dirs",
                                  "skill": skill, "base": str(base)}))
                return 1
            ts = tss[-1]
            rd = base / ts

    if no_bag:
        os.environ["HARNESS_HF_EVAL_NOBAG"] = "1"

    _emit("hf.push.start", data={"target": "eval", "skill": skill,
                                 "ts": ts, "run_dir": str(rd)})
    try:
        res = hf_eval_push.push_eval_run(skill, ts, rd,
                                         repo=repo, dry_run=dry_run)
    except Exception as exc:
        _emit("hf.push.failed", data={"target": "eval", "skill": skill,
                                      "error": str(exc)})
        print(json.dumps({"status": "failed", "error": str(exc)}),
              file=sys.stderr)
        return 2
    status = res.get("status")
    if status in ("pushed", "dry-run"):
        _emit("hf.pushed", data={"target": "eval", "skill": skill,
                                 "ts": ts, **{k: v for k, v in res.items()
                                              if k in ("repo_id",
                                                       "path_in_repo")}})
    elif status == "skipped":
        _emit("hf.push.skipped", data={"target": "eval", "skill": skill,
                                       "ts": ts,
                                       "reason": res.get("reason")})
    else:
        _emit("hf.push.failed", data={"target": "eval", "skill": skill,
                                      "ts": ts,
                                      "error": res.get("error") or res.get("reason")})
    print(json.dumps(res, indent=2, default=str))
    return 0 if status != "failed" else 2


# ── CLI ──────────────────────────────────────────────────────────────────────

def main(argv) -> int:
    ap = argparse.ArgumentParser(prog="hf_push")
    sub = ap.add_subparsers(dest="cmd", required=True)

    pt = sub.add_parser("trial",       help="Push one trial dir.")
    pt.add_argument("trial_dir")

    ps = sub.add_parser("skill",       help="Push one ~/skills/<name>/.")
    ps.add_argument("name")

    pe = sub.add_parser("experiment",  help="Push one runs/exp-<id>/.")
    pe.add_argument("exp_id")

    pm = sub.add_parser("messages",    help="Push state/messages/<exp_id>/.")
    pm.add_argument("exp_id")

    pev = sub.add_parser("eval",       help="Push one per-skill eval run.")
    pev.add_argument("skill")
    pev.add_argument("--ts", default=None,
                     help="timestamp dir under runs/_skill_eval/<skill>/")
    pev.add_argument("--run-dir", default=None,
                     help="override run dir path")
    pev.add_argument("--repo", default=None,
                     help="target HF dataset id; default $HARNESS_HF_EVAL_REPO")
    pev.add_argument("--dry-run", action="store_true",
                     help="write manifest + stage bag, skip the network")
    pev.add_argument("--no-bag", action="store_true",
                     help="never bundle a rosbag clip with this push")

    args = ap.parse_args(argv)
    if args.cmd == "trial":
        return push_trial(Path(args.trial_dir).resolve())
    if args.cmd == "skill":
        return push_skill(args.name)
    if args.cmd == "experiment":
        return push_experiment(args.exp_id)
    if args.cmd == "messages":
        return push_messages(args.exp_id)
    if args.cmd == "eval":
        return push_eval(args.skill, ts=args.ts, run_dir=args.run_dir,
                         repo=args.repo, dry_run=args.dry_run,
                         no_bag=args.no_bag)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
