# 8. Schemas

All payloads are JSON. Pydantic models in `control/harness_control/schemas.py` are the source of truth; `logging/schema.json` is the exported JSON-Schema used by external tooling and by Claude (so it can validate proposals).

### 8.1 ObservationFrame

```jsonc
{
  "trial_id": "exp-20260516T201030Z-0042",
  "t_robot": 12.345,              // seconds since trial.go
  "t_wall":  1715890245.123,      // unix
  "seq":     247,
  "proprio": {
    "qpos":  [/* J floats */],
    "qvel":  [/* J floats */],
    "ft":    [/* 6 floats, optional */]
  },
  "images": {                     // path-by-reference via shm
    "cam_1": "/tmp/harness-shm/exp-…/0042/cam_1/0000247.jpg",
    "cam_2": "/tmp/harness-shm/exp-…/0042/cam_2/0000247.jpg"
  },
  "semantic": null,               // SemanticObs when VLM enabled
  "extras":   {}                  // free-form: tactile, audio, battery, …
}
```

### 8.2 Action

```jsonc
{
  "trial_id": "...",
  "seq": 247,
  "kind": "joint" | "cartesian" | "twist" | "primitive",
  "vec":  [/* dim depends on kind */],
  "primitive": null,              // for kind=primitive: {"name":"arm_zero","args":{}}
  "ttl_ms": 200,                  // ignore if not consumed within ttl
  "source": "fast_llm" | "skill" | "vla" | "replan_hint"
}
```

### 8.3 Plan

```jsonc
{
  "trial_id": "...",
  "issued_t_robot": 12.0,
  "phase": "approach" | "grasp" | "lift" | "place" | "retract",
  "horizon_s": 3.0,
  "waypoints": [/* list of poses or joint targets */],
  "success_predicate": "object.lifted && ee.z > 0.4"
}
```

### 8.4 TrialSpec / TrialResult

```jsonc
// TrialSpec (Claude → runner)
{
  "trial_id":       "exp-…-0042",
  "skill":          "pick_socks",
  "skill_version":  "0a1b2c3",           // git sha of innate-os HEAD
  "conditions":     {                    // what varies between trials
    "object_pose":     [0.30, -0.10, 0.05, 0,0,0],
    "lighting":        "ambient",
    "distractors":     ["mug"]
  },
  "timeout_s":      45,
  "success_criteria_ref": "skills/pick_socks/success_criteria.py:succeeded"
}

// TrialResult (runner → store)
{
  "trial_id":       "exp-…-0042",
  "outcome":        "success" | "failure_timeout" | "failure_safety" | "failure_exception",
  "duration_s":     27.4,
  "metrics":        { "min_clearance_m": 0.12, "max_force_n": 8.4 },
  "episode_path":   "innate-os/skills/pick_socks/episodes/exp-…/0042.h5",
  "rosbag_path":    "runs/exp-…/bags/0042.mcap",
  "video_paths":    ["runs/exp-…/videos/0042_cam_1.mp4", "..."],
  "replan_count":   3,
  "judge_notes":    null                 // filled later by Claude consolidator
}
```

### 8.5 ExperimentPlan

```jsonc
{
  "exp_id":    "exp-20260516T201030Z",
  "skill":     "pick_socks",
  "baseline_skill_version": "0a1b2c3",
  "intent":    "improve recovery from initial mis-grasp",
  "trials":    [/* 50 × TrialSpec */],
  "success_threshold": 0.6,        // success rate that triggers eval pass
  "n_eval_trials":     20,
  "branch":    "skill/pick_socks/exp-20260516T201030Z",
  "claude_model": "claude-opus-4-7",
  "issued_at": "2026-05-16T20:10:30Z"
}
```

### 8.6 Episode (innate-os HDF5, unchanged)

```
/action               (T, A)    float64
/observations/qpos    (T, J)    float64
/observations/qvel    (T, J)    float64
/observations/images/cam_1   (T, H, W, 3)  uint8
/observations/images/cam_2   (T, H, W, 3)  uint8
attrs:
  trial_id, exp_id, skill, skill_version, outcome, conditions(json)
```

We append `attrs` to the existing layout — backwards-compatible with the training pipeline (which ignores unknown attrs).

### 8.7 LogEntry (JSONL, every line of every log file)

```jsonc
{
  "ts": "2026-05-16T20:11:03.421Z",
  "level": "info",                    // debug|info|warn|error
  "comp": "trial_runner",             // emitting component
  "exp_id": "exp-…",
  "trial_id": "exp-…-0042",
  "event": "trial.success",           // dotted event name (machine-grep-able)
  "data": { /* event-specific */ }
}
```

A single JSON-Schema validates this for any downstream tool, and Claude is told to validate proposals against it.

---

