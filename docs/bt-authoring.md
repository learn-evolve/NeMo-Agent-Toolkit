# Behavior Trees and Skill Authoring

## Files and Schema

Behavior trees are JSON files under:

```text
/home/jetson1/.learning-harness/learning-harness/
```

They validate against:

```text
/home/jetson1/.learning-harness/contracts/bt.schema.json
```

The Python compiler/helper lives at:

```text
/home/jetson1/.learning-harness/pylib/harness/bt_compile.py
```

The runtime dispatcher calls:

```text
/home/jetson1/skills/bt-runner/skill.py
```

## Validation

```sh
harness bt validate /home/jetson1/.learning-harness/learning-harness/root.json
uv run pytest tests/test_bt_assets.py
```

`tests/test_bt_assets.py` validates JSON assets and confirms subtree expansion
for the root tree.

## Node Types

Common supported node types:

| Node | Purpose |
| --- | --- |
| `sequence` | Ordered steps |
| `selector` | Fallback branches |
| `parallel` | Concurrent branches |
| `retry` | Retry a child a bounded number of times |
| `inverter` | Invert child success/failure |
| `timeout` | Tick-count timeout decorator |
| `always_success` | Deterministic success leaf |
| `always_failure` | Deterministic failure leaf |
| `wait` | Run for N ticks |
| `wait_seconds` | Wall-clock wait |
| `service_check` | Confirm a pidfile-backed service is alive |
| `skill` | Spawn a short-lived skill process |
| `bus_emit` | Publish JSON to Redis |
| `bus_wait` | Wait for matching Redis message |
| `llm_decision` | Request a model decision through the bus or stub in tests |
| `push_and_prune` | Dataset janitor leaf |
| `subtree` | Compile-time include |

Check `contracts/bt.schema.json` before adding or editing node fields.

## Preferred Runtime Pattern

BTs should orchestrate by contract, not by owning ROS controllers directly.

Preferred:

```json
{
  "name": "set_task",
  "type": "bus_emit",
  "channel": "ctl.task.set",
  "payload": {
    "prompt": "pick up the yellow block",
    "meta": {"source": "trial-loop"}
  }
}
```

Then wait:

```json
{
  "name": "wait_complete",
  "type": "bus_wait",
  "channel": "ctl.task.complete",
  "timeout_ticks": 600,
  "match": {"focus": "yellow"}
}
```

Avoid direct raw motion leaves unless they call a named skill that owns safety
and verification.

## Subtrees

Use `subtree` for reuse:

```json
{
  "name": "trial_loop",
  "type": "subtree",
  "path": "subtrees/trial-loop.json"
}
```

Subtree expansion is compile-time and cycle-checked. A cycle raises a
validation failure before execution.

## Skill Leaves

A skill leaf spawns:

```text
$HARNESS_SKILLS_ROOT/<skill>/skill.py
```

It logs stdout/stderr to:

```text
runs/_logs/skills/<skill>/latest.log
```

Use skill leaves for bounded, one-shot actions. Long-running services should
be supervised by `harness up` and signaled over Redis.

## Authoring Rules

Generated BTs and skills must:

- validate against schema before execution,
- use real channel names from `contracts/channels.yaml`,
- use real skill names under `/home/jetson1/skills`,
- include finite timeouts,
- publish a clear `meta.source` for commands,
- keep motion authority inside named skills/services,
- leave proposed outputs under `learning-harness/proposed/` until promoted.

## Refine Loop

The intended loop is:

1. Run a trial.
2. Close and validate its artifacts.
3. Run postmortem or `harness oe stuck` on failures.
4. Generate a proposed BT or patch.
5. Validate with `harness bt validate` and `uv run pytest`.
6. Promote manually after review.

Automatic generation is acceptable; automatic unreviewed promotion is not.
