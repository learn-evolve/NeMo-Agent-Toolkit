# Authoring behavior trees

The LLM-editable substrate is **JSON** validated against `contracts/bt.schema.json`. `bt-runner` compiles the JSON to a py_trees graph and ticks it.

## File shape

```json
{
  "version": 1,
  "tree_id": "stable-id/v1",
  "description": "human-readable summary — surfaced in narration",
  "root": { ... a single Node ... }
}
```

`version` is the schema generation (bump on incompatible changes). `tree_id` is what postmortem proposals reference.

## Node types

Every node has `type` (required) and `name` (optional but recommended — appears in narration).

### Composites

| `type` | Required fields | Semantics |
|---|---|---|
| `sequence` | `children` (≥1) | Tick L→R. SUCCESS if all succeed. FAILURE on first failure. RUNNING while a child runs. **Memory:** keeps cursor across ticks (RUNNING resumes where it left off). |
| `selector` | `children` (≥1) | Tick L→R. SUCCESS on first success (short-circuit). FAILURE if all fail. **Memory:** keeps cursor. |
| `parallel` | `children` (≥1), `policy` (`success_on_one` \| `success_on_all`) | Tick all children every tick. `success_on_one` → SUCCESS as soon as any child succeeds. `success_on_all` → SUCCESS only when all do. |

### Decorators

| `type` | Required | Semantics |
|---|---|---|
| `retry` | `n` (≥1), `child` | Retry child up to n times on FAILURE. Resets child between attempts. |
| `inverter` | `child` | SUCCESS ↔ FAILURE; RUNNING passes through. |
| `timeout` | `ticks` (≥1), `child` | If child stays RUNNING > `ticks` ticks, force FAILURE. **Tick-based, not wall-clock.** |

### Leaves

| `type` | Required | Semantics |
|---|---|---|
| `always_success` | — | Returns SUCCESS. |
| `always_failure` | — | Returns FAILURE. |
| `wait` | `ticks` | RUNNING for N ticks, then SUCCESS. |
| `wait_seconds` | `seconds` | RUNNING until N wall-clock seconds elapse since entry. Use for periodic gates. |
| `fake_motion` | `succeed_at_attempt`, `tick_cost`? | Test leaf — succeeds on the Nth retry. Useful inside Retry. |
| `skill` | `skill`, `args`?, `timeout_s`? | Spawn `~/skills/<skill>/skill.py` as a subprocess. RUNNING while alive. SUCCESS on exit 0. **Set `timeout_s: 1800` for Opus-driven or OpenEvolve leaves; default 30.** |
| `bus_emit` | `channel`, `payload` | Publish JSON to a Redis channel. SUCCESS unless Redis is down. |
| `bus_wait` | `channel`, `timeout_ticks`?, `match`? | **Block until a matching message arrives on a Redis pubsub channel.** This is the BT's way to OBSERVE the continuous planner without calling blocking skills. `match` is an optional `{key: value}` equality filter on the JSON payload (omit to succeed on any message). `timeout_ticks` defaults to 600 (≈60s at 10Hz). Returns SUCCESS on match, FAILURE on timeout. |
| `llm_decision` | `prompt`, `output_schema_ref`?, `model`?, `cache_key`? | Event-driven LLM request: publishes on `ctl.agent.llm-leaf.request`, RUNNING until reply lands on `ctl.agent.llm-leaf.reply`. Cached per `cache_key` per trial. Without a live responder (run `harness bt respond`), uses a stub reply. |
| `subtree` | `path` | Inline the root of another tree file at this position. Relative to the parent tree's directory. Compiler expands + re-validates; cycles caught at compile time. |
| `push_and_prune` | (all optional) `min_age_s`, `max_per_tick`, `require_confirm`, `dry_run`, `delete_h5_on_failure` | The janitor leaf. See [`hf-and-disk.md`](hf-and-disk.md). |

### The bus_emit + bus_wait pattern (THE primary BT idiom)

This is how the BT planner interacts with the continuous planner. The
BT signals what it wants and waits to be told it happened. **Do not
write subtrees that call blocking pick/arm/perception skill leaves** —
those are the wrong layer; the continuous services do that work and the
BT just signals + observes.

```json
{
  "type": "sequence",
  "children": [
    {"type": "bus_emit",
     "channel": "ctl.task.set",
     "payload": {"color": "yellow", "shape": "block",
                 "prompt": "find a yellow block",
                 "crate_xyz": [0.20, -0.25, 0.20]}},
    {"type": "selector",
     "children": [
       {"type": "bus_wait",
        "channel": "ctl.task.complete",
        "match": {"focus": "yellow"},
        "timeout_ticks": 900},
       {"type": "always_success", "name": "timeout-fallback"}
     ]}
  ]
}
```

The continuous services that listen for `ctl.task.set` and emit
`ctl.task.complete` are `task_supervisor`, `task_filter_node` (via the
goal_router bridge to `/task/prompt`), etc. See [`architecture.md`]
(architecture.md) for the full channel↔service map.

## Minimal examples

### A sequence that retries a flaky leaf

```json
{
  "version": 1, "tree_id": "ex/retry/v1",
  "root": {
    "type": "sequence",
    "children": [
      { "type": "always_success", "name": "preamble" },
      {
        "type": "retry", "n": 3,
        "child": { "type": "fake_motion", "name": "wobble",
                   "succeed_at_attempt": 2 }
      }
    ]
  }
}
```

### Periodic hourly gate

```json
{
  "version": 1, "tree_id": "ex/hourly/v1",
  "root": {
    "type": "retry", "n": 1000000,
    "child": {
      "type": "sequence",
      "children": [
        { "type": "wait_seconds", "seconds": 3600 },
        { "type": "bus_emit", "channel": "evt.log",
          "payload": { "event": "hour.tick" } }
      ]
    }
  }
}
```

### Spawn a skill with a long timeout

```json
{
  "type": "skill",
  "skill": "high-postmortem",
  "args": ["once"],
  "timeout_s": 1800
}
```

### Subtree composition

```
my-tree/
  root.json                  ─┐
  subtrees/                   │   includes by relative path
    observe-once.json        ◀┘
    recover-and-retry.json
```

```json
{ "type": "subtree", "name": "ground-state",
  "path": "subtrees/observe-once.json" }
```

## CLI loop

```sh
# Author / edit a tree.
$EDITOR ~/.learning-harness/learning-harness/subtrees/my-new.json

# Validate before running.
harness bt validate ~/.learning-harness/learning-harness/subtrees/my-new.json

# Run it (no bot needed if all leaves are pure-engine).
harness bt run ~/.learning-harness/learning-harness/subtrees/my-new.json --trace

# When a postmortem proposes a tweak, apply as a JSON Patch.
harness bt apply-patch <old-tree.json> <patch.json> --out <new-tree.json>
```

## LLM-driven authoring

Two agents touch trees:

- **`high-skill-author`** *(Phase A stub)* — invoked on 5-failure streaks; future versions will write new `~/skills/<name>/`.
- **`bt-author`** *(v1 stub)* — request/reply on `ctl.bt-author.{request,reply}`; receives `{tree, goal}`, emits a JSON Patch. Stub returns `[]` (no-op) so the round-trip can be tested without API spend.

The patch produced by either is run through `harness bt apply-patch` → `harness bt validate` → `harness bt run` as a gate before it lands in `learning-harness/`.

## What the schema does *not* validate

- Whether a referenced skill name actually exists in `~/skills/`. Misspellings only surface at first tick of the `skill` leaf.
- Whether the `payload` shape on `bus_emit` matches the channel's expected payload (`contracts/channels.yaml` is the reference, not enforced).
- Whether `output_schema_ref` in `llm_decision` is reachable. The compiler doesn't pre-load it; only the leaf at first reply.
- Whether `timeout_s` on a `skill` leaf is realistic for that skill. Default is 30s — Opus or OpenEvolve leaves *will* hit it. Always set explicitly.

Use `harness test-cycle` to catch many of these before running a tree.
