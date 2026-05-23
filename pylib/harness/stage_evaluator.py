"""Stage evaluator snapshots for planning, pre/post skill, and final judging.

The evaluator is intentionally a harness-side artifact builder. Runtime capture
is best-effort: it reads cached Redis observation keys when Redis is available
and writes a stable JSON record even when the robot is offline. A later VLM
call can consume the final manifest with before/after images, detections, and
task metadata.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any


HARNESS_ROOT = Path(os.environ.get("HARNESS_ROOT", Path.home() / ".learning-harness"))
RUNS_ROOT = Path(os.environ.get("HARNESS_RUNS_ROOT", HARNESS_ROOT / "runs"))
REDIS_URL = os.environ.get("HARNESS_REDIS_URL", "redis://127.0.0.1:6379/0")

OBS_KEYS = [
    "obs.proprio:last",
    "obs.image.cam_1:last",
    "obs.image.cam_2:last",
    "obs.vision.eye_left:last",
    "obs.vision.eye_right:last",
    "obs.vision.wrist:last",
    "obs.target_pose:last",
    "obs.arm_planner_status:last",
    "evt.scene.wrist.detailed:last",
    "evt.scene.eyes.detailed:last",
    "obs.world.snapshot:last",
]


@dataclass(frozen=True)
class StageCapture:
    trial_id: str
    stage: str
    step: str
    path: Path
    data: dict[str, Any]


def _now() -> float:
    return time.time()


def _json_or_raw(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, bytes):
        value = value.decode("utf-8", errors="replace")
    if not isinstance(value, str):
        return value
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return {"_raw": value}


def _redis_snapshot(keys: list[str] = OBS_KEYS) -> dict[str, Any]:
    try:
        import redis  # type: ignore

        r = redis.Redis.from_url(REDIS_URL, socket_connect_timeout=0.25, socket_timeout=0.25)
        vals = r.mget(keys)
    except Exception as exc:
        return {"_error": f"redis_unavailable: {exc}"}
    out: dict[str, Any] = {}
    for key, val in zip(keys, vals):
        out[key.removesuffix(":last")] = _json_or_raw(val)
    return out


def _trial_dir(trial_id: str, exp_id: str | None = None, runs_root: Path = RUNS_ROOT) -> Path:
    if exp_id:
        return runs_root / f"exp-{exp_id}" / "trials" / trial_id
    matches = sorted(
        runs_root.glob(f"exp-*/trials/{trial_id}"),
        key=lambda p: p.stat().st_mtime if p.exists() else 0,
        reverse=True,
    )
    if matches:
        return matches[0]
    return runs_root / "exp-manual" / "trials" / trial_id


def _image_refs(obs: dict[str, Any]) -> dict[str, Any]:
    refs: dict[str, Any] = {}
    for label, key in (("eye_left", "obs.image.cam_1"), ("wrist", "obs.image.cam_2")):
        msg = obs.get(key)
        if isinstance(msg, dict):
            refs[label] = {
                "path": msg.get("path"),
                "stamp": msg.get("stamp"),
                "seq": msg.get("seq"),
                "width": msg.get("width"),
                "height": msg.get("height"),
                "encoding": msg.get("encoding"),
            }
    return refs


def _detections(obs: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for label, key in (
        ("eye_left", "obs.vision.eye_left"),
        ("eye_right", "obs.vision.eye_right"),
        ("wrist", "obs.vision.wrist"),
    ):
        msg = obs.get(key)
        if isinstance(msg, dict):
            out[label] = {
                "camera": msg.get("camera", label),
                "model": msg.get("model"),
                "n_total": msg.get("n_total"),
                "n_kept": msg.get("n_kept"),
                "detections": msg.get("detections", []),
            }
    return out


def capture_stage(
    *,
    trial_id: str,
    stage: str,
    step: str = "",
    task: str = "",
    exp_id: str | None = None,
    outcome_hint: str = "",
    extra: dict[str, Any] | None = None,
    runs_root: Path = RUNS_ROOT,
) -> StageCapture:
    """Write one stage snapshot and return it."""
    trial_dir = _trial_dir(trial_id, exp_id, runs_root)
    eval_dir = trial_dir / "evaluation"
    eval_dir.mkdir(parents=True, exist_ok=True)
    ts = _now()
    obs = _redis_snapshot()
    data = {
        "schema": "stage_capture/v1",
        "ts": ts,
        "trial_id": trial_id,
        "exp_id": exp_id,
        "stage": stage,
        "step": step,
        "task": task,
        "outcome_hint": outcome_hint,
        "image_refs": _image_refs(obs),
        "detections": _detections(obs),
        "scene": {
            "wrist": obs.get("evt.scene.wrist.detailed"),
            "eyes": obs.get("evt.scene.eyes.detailed"),
        },
        "world": obs.get("obs.world.snapshot"),
        "target_pose": obs.get("obs.target_pose"),
        "arm_planner_status": obs.get("obs.arm_planner_status"),
        "raw_observation_keys": sorted(obs.keys()),
        "extra": extra or {},
    }
    safe_stage = "".join(c if c.isalnum() or c in "._-" else "_" for c in stage)
    safe_step = "".join(c if c.isalnum() or c in "._-" else "_" for c in (step or "stage"))
    out = eval_dir / f"{int(ts * 1000)}-{safe_stage}-{safe_step}.json"
    out.write_text(json.dumps(data, indent=2, default=str) + "\n", encoding="utf-8")
    (eval_dir / "latest.json").write_text(json.dumps(data, indent=2, default=str) + "\n")
    return StageCapture(trial_id=trial_id, stage=stage, step=step, path=out, data=data)


def _load_stage_files(trial_dir: Path) -> list[dict[str, Any]]:
    rows = []
    for path in sorted((trial_dir / "evaluation").glob("*.json")):
        if path.name in {"latest.json", "final_manifest.json", "vlm_request.json"}:
            continue
        try:
            row = json.loads(path.read_text(encoding="utf-8"))
            row["_path"] = str(path)
            rows.append(row)
        except (OSError, json.JSONDecodeError):
            continue
    return rows


def _b64_image(path: str | None, max_bytes: int = 1_500_000) -> str | None:
    if not path:
        return None
    p = Path(path)
    if not p.is_file() or p.stat().st_size > max_bytes:
        return None
    return base64.b64encode(p.read_bytes()).decode("ascii")


def build_final_manifest(
    *,
    trial_id: str,
    exp_id: str | None = None,
    task: str = "",
    runs_root: Path = RUNS_ROOT,
    include_image_b64: bool = False,
) -> Path:
    trial_dir = _trial_dir(trial_id, exp_id, runs_root)
    eval_dir = trial_dir / "evaluation"
    eval_dir.mkdir(parents=True, exist_ok=True)
    stages = _load_stage_files(trial_dir)
    before = next((s for s in stages if s.get("stage") in {"planning", "pre_task", "pre_skill"}), None)
    after = next((s for s in reversed(stages) if s.get("stage") in {"post_task", "post_skill", "final"}), None)
    manifest = {
        "schema": "task_evaluation_manifest/v1",
        "ts": _now(),
        "trial_id": trial_id,
        "exp_id": exp_id,
        "task": task,
        "stage_count": len(stages),
        "stages": stages,
        "before": before,
        "after": after,
        "vlm_judgement_schema": {
            "success": "boolean",
            "confidence": "number 0..1",
            "changed_objects": "array",
            "evidence": "array of short strings",
            "failure_reason": "string or null",
            "next_action": "string",
        },
    }
    if include_image_b64:
        for key in ("before", "after"):
            block = manifest.get(key)
            if isinstance(block, dict):
                refs = block.get("image_refs") or {}
                if isinstance(refs, dict):
                    block["image_b64"] = {
                        name: _b64_image(ref.get("path") if isinstance(ref, dict) else None)
                        for name, ref in refs.items()
                    }
    out = eval_dir / "final_manifest.json"
    out.write_text(json.dumps(manifest, indent=2, default=str) + "\n", encoding="utf-8")
    return out


def build_vlm_request(manifest_path: Path) -> Path:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    prompt = (
        "Judge whether the robot task succeeded using before/after images, "
        "segmented object detections, scene summaries, and world/map context. "
        "Return only JSON matching vlm_judgement_schema. Compare object "
        "locations, target presence, grasp/place state, and whether the scene "
        "changed in the intended way."
    )
    req = {
        "model": os.environ.get("LLM_SHIM_MODEL", os.environ.get("HARNESS_REASONING_MODEL", "gpt-5.4-mini")),
        "messages": [
            {"role": "system", "content": "You are a strict robot task evaluator. Output JSON only."},
            {"role": "user", "content": prompt + "\n\nMANIFEST:\n" + json.dumps(manifest, default=str)},
        ],
        "temperature": 0,
    }
    out = manifest_path.with_name("vlm_request.json")
    out.write_text(json.dumps(req, indent=2, default=str) + "\n", encoding="utf-8")
    return out


def judge_with_vlm(
    *,
    trial_id: str,
    exp_id: str | None = None,
    task: str = "",
    runs_root: Path = RUNS_ROOT,
    shim_url: str | None = None,
    timeout_s: float = 60.0,
) -> Path:
    manifest = build_final_manifest(trial_id=trial_id, exp_id=exp_id, task=task, runs_root=runs_root)
    req_path = build_vlm_request(manifest)
    req = json.loads(req_path.read_text(encoding="utf-8"))
    url = shim_url or os.environ.get("LLM_SHIM_URL", "http://127.0.0.1:11435/v1/chat/completions")
    http_req = urllib.request.Request(
        url,
        data=json.dumps(req).encode("utf-8"),
        headers={"content-type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(http_req, timeout=timeout_s) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        data = json.loads(raw)
        content = (((data.get("choices") or [{}])[0].get("message") or {}).get("content") or raw)
    except Exception as exc:
        content = json.dumps({"success": False, "confidence": 0.0, "failure_reason": str(exc)})
    out = manifest.with_name("vlm_judgement.json")
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError:
        parsed = {"success": False, "confidence": 0.0, "raw": content}
    out.write_text(json.dumps(parsed, indent=2, default=str) + "\n", encoding="utf-8")
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="harness-evaluate")
    sub = p.add_subparsers(dest="cmd", required=True)
    cap = sub.add_parser("capture")
    cap.add_argument("--trial-id", default=os.environ.get("HARNESS_TRIAL_ID", "manual"))
    cap.add_argument("--exp-id", default=os.environ.get("HARNESS_EXP_ID"))
    cap.add_argument("--stage", required=True)
    cap.add_argument("--step", default="")
    cap.add_argument("--task", default="")
    cap.add_argument("--outcome-hint", default="")
    final = sub.add_parser("finalize")
    final.add_argument("--trial-id", default=os.environ.get("HARNESS_TRIAL_ID", "manual"))
    final.add_argument("--exp-id", default=os.environ.get("HARNESS_EXP_ID"))
    final.add_argument("--task", default="")
    final.add_argument("--include-image-b64", action="store_true")
    judge = sub.add_parser("judge")
    judge.add_argument("--trial-id", default=os.environ.get("HARNESS_TRIAL_ID", "manual"))
    judge.add_argument("--exp-id", default=os.environ.get("HARNESS_EXP_ID"))
    judge.add_argument("--task", default="")
    judge.add_argument("--shim-url", default=None)
    judge.add_argument("--timeout-s", type=float, default=60.0)
    args = p.parse_args(argv)
    if args.cmd == "capture":
        row = capture_stage(
            trial_id=args.trial_id,
            exp_id=args.exp_id,
            stage=args.stage,
            step=args.step,
            task=args.task,
            outcome_hint=args.outcome_hint,
        )
        print(row.path)
        return 0
    if args.cmd == "judge":
        out = judge_with_vlm(
            trial_id=args.trial_id,
            exp_id=args.exp_id,
            task=args.task,
            shim_url=args.shim_url,
            timeout_s=args.timeout_s,
        )
        print(out)
        return 0
    manifest = build_final_manifest(
        trial_id=args.trial_id,
        exp_id=args.exp_id,
        task=args.task,
        include_image_b64=args.include_image_b64,
    )
    req = build_vlm_request(manifest)
    print(manifest)
    print(req)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
