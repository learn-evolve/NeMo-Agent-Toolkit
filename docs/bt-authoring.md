# Authoring + refining behavior trees

The LLM-editable substrate is **JSON** validated against
`contracts/bt.schema.json`. `bt-runner` compiles the JSON to a py_trees
graph and ticks it. Postmortem agents propose JSON Patches. The
**refine loop** (postmortem → bt-author → patch → next tree) closes the
test-improve cycle.

## File shape

```json
{
  "version": 1,
  "tree_id": "stable-id/v1",
  "description": "human-readable summary — surfaced in narration",
  "root": { ... a single Node ... }
}
```

`version` is the schema generation. `tree_id` is what postmortem
proposals reference.

## Node types

Every node has `type` (required) and `name` (optional but recommended —
appears in narration).

### Composites

| `type` | Required | Semantics |
|---|---|---|
| `sequence` | `children` (≥1) | Tick L→R. SUCCESS if all succeed; FAILURE on first failure; RUNNING while a child runs. Memory: resumes on RUNNING. |
| `selector` | `children` (≥1) | Tick L→R. SUCCESS on first success (short-circuit); FAILURE if all fail. Memory: resumes. |
| `parallel` | `children` (≥1), `policy` | `success_on_one` → SUCCESS as soon as any child succeeds. `success_on_all` → SUCCESS only when all do. |

### Decorators

| `type` | Required | Semantics |
|---|---|---|
| `retry` | `n` (≥1), `child` | Retry child up to n times on FAILURE. Resets between attempts. |
| `inverter` | `child` | SUCCESS ↔ FAILURE; RUNNING passes through. |
| `timeout` | `ticks` (≥1), `child` | Force FAILURE if RUNNING > ticks. **Tick-based, not wall-clock.** |

### Leaves

| `type` | Required | Semantics |
|---|---|---|
| `always_success` | — | Returns SUCCESS. |
| `always_failure` | — | Returns FAILURE. |
| `wait` | `ticks` | RUNNING for N ticks, then SUCCESS. |
| `wait_seconds` | `seconds` | RUNNING until N wall-clock seconds elapse. |
| `fake_motion` | `succeed_at_attempt`, `tick_cost`? | Test leaf — succeeds on Nth retry. |
| `skill` | `skill`, `args`?, `timeout_s`? | Spawn `~/skills/<skill>/skill.py` as subprocess. **Set `timeout_s: 1800` for Opus or OpenEvolve leaves; default 30.** Clamped to 600s in schema. |
| `bus_emit` | `channel`, `payload` | Publish JSON to a Redis channel. |
| `bus_wait` | `channel`, `timeout_ticks`?, `match`? | **Block until a matching message arrives.** `match` is an optional `{key: value}` equality filter; omit to succeed on any message. `timeout_ticks` default 600 (≈60s @ 10Hz). |
| `llm_decision` | `prompt`, `output_schema_ref`?, `model`?, `cache_key`? | Event-driven LLM request on `ctl.agent.llm-leaf.{request,reply}`. Cached per `cache_key` per trial. Stub responder via `harness bt respond`. |
| `subtree` | `path` | Inline another tree at this position. Path relative to parent file's dir. |
| `push_and_prune` | (all optional) `min_age_s`, `max_per_tick`, `require_confirm`, `dry_run`, `delete_h5_on_failure` | The janitor leaf. See [`data-pipeline.md`](data-pipeline.md). |
| `service_check` | `service` | Assert a continuous-service is alive. Use for daemons instead of `skill` leaves. |

### The bus_emit + bus_wait pattern (THE primary BT idiom)

This is how the BT planner interacts with the continuous planner. **Do
NOT write subtrees that call blocking pick/arm/perception skill leaves**
— those are the wrong layer.

```json
{
  "type": "sequence",
  "children": [
    {"type": "bus_emit",
     "channel": "ctl.task.set",
     "payload": {"color": "yellow", "prompt": "find a yellow block"}},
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

## Generic search-style BT (recommended pattern)

Operator pivot, May 2026: don't hardcode colors, basket coords, retry
counts, etc. in the BT JSON. The BT is a **search structure**:

1. Wait for message (`bus_wait` on detection or task channel)
2. Validate (`inspect_scene` slow VLM tick)
3. Publish target to online MPPI (`ctl.look_around.target` or
   `ctl.goal.override`)
4. Loop to detect and adjust
5. Slow VLM tick keeps refreshing the chosen target

The canonical example is
`learning-harness/subtrees/find_pick_place_search.json` — no hardcoded
args; every concrete value is filled by `bt-author` at deployment or
read from existing skill defaults.

```json
{
  "type": "parallel",
  "policy": "success_on_one",
  "children": [
    { "type": "retry", "n": 60,
      "child": {
        "type": "sequence",
        "children": [
          { "type": "wait_seconds", "seconds": 6.0 },
          { "type": "skill", "skill": "inspect_scene",
            "args": ["--mode", "scene"], "timeout_s": 30.0 }
        ]
      }
    },
    { "type": "bus_wait",
      "channel": "ctl.task.complete",
      "timeout_ticks": 6000 }
  ]
}
```

## Minimal examples

### Sequence with retry

```json
{
  "version": 1, "tree_id": "ex/retry/v1",
  "root": {
    "type": "sequence",
    "children": [
      { "type": "always_success", "name": "preamble" },
      { "type": "retry", "n": 3,
        "child": { "type": "fake_motion", "succeed_at_attempt": 2 } }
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

### Long-timeout LLM leaf

```json
{ "type": "skill", "skill": "high-postmortem",
  "args": ["once"], "timeout_s": 1800 }
```

### Subtree composition

```
my-tree/
  root.json                 ─┐
  subtrees/observe-once.json◀┘   includes by relative path
```

```json
{ "type": "subtree", "name": "ground-state",
  "path": "subtrees/observe-once.json" }
```

## CLI loop

```sh
$EDITOR ~/.learning-harness/learning-harness/subtrees/my-new.json
harness bt validate ~/.learning-harness/learning-harness/subtrees/my-new.json
harness bt run ~/.learning-harness/learning-harness/subtrees/my-new.json --trace
# When a postmortem proposes a tweak:
harness bt apply-patch <old-tree.json> <patch.json> --out <new-tree.json>
```

## Adding a new skill / agent

```sh
harness skills new <name>           # ~/skills/<name>/{SKILL.md, skill.py, success/, failure/}
harness agents-share new <name>     # ~/agents/<name>/{AGENT.md, agent.py, prompts/, tools/, ...}
harness test-cycle --only <name>    # smoke check
```

The SKILL.md docstring **must** contain `Success:`, `Failure:`, and
`Metrics:` markers — `test-cycle` rejects skills that don't. Register
in `contracts/routes.yaml` if the skill is bus-driven:

```yaml
routes:
  "ctl.my.channel":
    - my-skill
targets:
  my-skill: { kind: skill, name: my-skill, mode: in_thread }
```

The `mid-corrector` is the cleanest agent reference: deferred Anthropic
import, forced tool use, prompt caching, worker-thread cancellation.

## The refine loop — test → trial → postmortem → bt-author → patch

```
bt-runner ticks tree
   │
   ├── ctl.trial.start ────────────────► log-stream opens runs/<trial>/
   │   ctl.trial.go                      bag-recorder starts ros2 bag
   │
   │ ... attempt subtree runs ...
   │
   ├── ctl.trial.stop ────────────────► log-stream finalizes
   │                                     bag-recorder SIGINTs
   │                                     high-postmortem writes
   │                                       summary.md / proposal.md /
   │                                       proposal.diff
   │                                     episode-close writes index.json,
   │                                       pushes to HF (deferred or
   │                                       per-trial)
   │
   ├── (postmortem proposes BT edit) ─► ctl.bt-author.request
   │                                     {tree, goal, corr_id}
   │
   ├── bt-author (Claude shim) ───────► ctl.bt-author.reply
   │                                     {corr_id, patch, rationale}
   │
   └── (operator) harness bt apply-patch <tree> <patch>
                  harness bt validate <new-tree>
                  harness bt run <new-tree>
```

### Today (May 2026)

| Step | Status |
|---|---|
| bt-runner emits ctl.trial.start/stop | live |
| log-stream writes trial dir | live |
| high-postmortem writes proposal.diff | live |
| bt-author serves Claude-backed patches via shim | **v2 live** (set `HARNESS_BT_AUTHOR_STUB=1` for no-op) |
| Auto-bridge postmortem.diff → ctl.bt-author.request | not yet — see `learning-harness/meta/refine.json` for the request-side helper tree |
| `harness bt apply-patch` | live |
| Auto-apply approved patches | strictly opt-in; patches land in `learning-harness/proposed/<tree>.next.json` |

The two gaps that prevent fully-automatic loop closure:

1. **Auto-bridge** — high-postmortem (or episode-close) should publish
   `ctl.bt-author.request` when `proposal.diff` is non-empty.
2. **Policy** — when (or whether) to auto-apply patches. Today every
   patch requires operator promotion.

## bt-author (v2)

Subscribes to `ctl.bt-author.request`; for each request, asks the local
claude-shim for an RFC-6902 patch against the supplied tree; publishes
on `ctl.bt-author.reply`.

System prompt forces strict JSON output:

```
{"patch": [<RFC-6902 ops>], "rationale": "<one short paragraph>"}
```

Rules baked into the prompt:

- Only `add`, `remove`, `replace` ops.
- JSON-pointer paths into the input tree.
- Smallest patch that achieves the goal.
- Every `add`/`replace` value must be a valid BT node/scalar.
- Return `{"patch": [], "rationale": "..."}` if no safe edit exists.

Per-op shape check rejects bad ops before reply. Empty patch + reason
on any failure (shim down, timeout, malformed JSON) — the round-trip
never wedges.

Request payload:

```json
{
  "corr_id": "...",
  "tree": { /* full JSON tree */ },
  "goal": "1-2 sentences describing the refinement intent",
  "model": "claude-haiku-4-5-20251001"
}
```

Reply payload: `{corr_id, patch, rationale, model_used}`.

Env vars: `HARNESS_BT_AUTHOR_MODEL`, `HARNESS_BT_AUTHOR_TIMEOUT_S` (45s
default), `HARNESS_BT_AUTHOR_SHIM_URL` (default
`http://127.0.0.1:11435/v1/chat/completions`), `HARNESS_BT_AUTHOR_STUB=1`
to force the v1 no-op behaviour.

## What the schema does NOT validate

- Whether a referenced skill name actually exists in `~/skills/`.
- Whether the `payload` on `bus_emit` matches the channel's expected
  shape (`contracts/channels.yaml` is reference, not enforced).
- Whether `output_schema_ref` in `llm_decision` is reachable.
- Whether `timeout_s` on a `skill` leaf is realistic. Default is 30s —
  Opus or OpenEvolve leaves *will* hit it. Always set explicitly.

Use `harness test-cycle` to catch many of these before running a tree.

## OpenEvolve — `harness oe`

Thin wrapper around `vendor/openevolve/openevolve-run.py`. The harness
ships several projects under `oe-skills/`:

| Project | Purpose |
|---|---|
| `plan` | Evolves the orchestration plan at `runs/plans/bt-orchestration-plan.md` |
| `stuck` | "We're stuck on a bug" debug-plan evolver (see below) |
| `task_prompt_refine` | Wrapped by `prompt_refine` skill — refines raw verbal task into structured plan |
| `task_plan_synth` | Wrapped by `plan_synth` skill — synthesises BT-like plan from refined prompt + obs telemetry |

```sh
harness oe list                          # projects under oe-skills/
harness oe run <project> [args...]       # run a project end-to-end
harness oe stuck [--cycles N] [--note]   # stuck-bug workflow
harness oe path <project>                # absolute path
```

### Project layout

Each project under `oe-skills/<name>/`:

| File | Purpose |
|---|---|
| `initial_program.md` | Seed program (markdown is fine; .py also supported) |
| `evaluator.py` | `evaluate(path) -> dict[str, float]` with `combined_score ∈ [0,1]` |
| `config.yaml` | OpenEvolve config; `llm.api_base` points at the Claude shim |
| `README.md` | Project-local notes |

`harness oe run` auto-starts the Claude shim (`harness claude-shim up`)
unless `--no-shim`. Outputs land at `runs/oe/<project>/<timestamp>/`.

Each iteration ≈ one Claude API call via the shim
(`claude-sonnet-4-6` default) ≈ $0.20–0.60 and ~90–130 s. Switch to
Haiku in the project's `config.yaml` for cheaper experiments.

### `harness oe stuck` — debug workflow

Run when the robot has been failing the same task and local agents
aren't getting us out.

```sh
harness oe stuck --cycles 10 \
  --note "navigation skill keeps timing out on the doorway frame"
```

After ~20 minutes the plan lands at
`runs/oe/stuck/<timestamp>/best/best_program.md` — read it,
follow §3 ("Concrete next steps") in order.

The workflow:

1. `cmd/learn/oe_gather_context.py` scans `runs/` for the 5 most recent
   failures, copies trial.json + JSONL tails, summarizes into
   `oe-skills/stuck/context/recent_failures.md`,
   `already_tried.md` (prior postmortem proposals),
   `narration_tail.txt` (last 200 lines).
2. Auto-starts claude-shim if down.
3. Runs OpenEvolve for `--cycles N` (default 10). Each cycle Claude reads
   the context bundle (Read tool), optionally WebSearches the exact
   error, rewrites the document, avoids re-proposing what's in
   `already_tried.md`.
4. Writes `best/best_program.md` and prints metrics.

Output document — seven sections:

| § | Section | Contents |
|---|---|---|
| 1 | Root-cause hypothesis | Most likely cause + 2–3 ranked alternatives |
| 2 | Why prior attempts failed | For each, the bad assumption |
| 3 | Concrete next steps | ≥3 actions not in already_tried, each reproducible |
| 4 | Cloud log shipping | `ros2 bag` + `harness hf trial` + cloud-side analysis |
| 5 | Web-search & web-fetch debug | Cited URLs |
| 6 | Verification | Exact metric / channel / file that flips on a fix |
| 7 | Escalation | What to do if §3 doesn't resolve it |

Rubric (each candidate scored 0–1; mean = `combined_score`):

| Dimension | Reward |
|---|---|
| `sections` | Required headings present |
| `anchors` | Real on-disk path refs |
| `concrete_cli` | Concrete commands |
| `cloud_logs` | Mentions ros2 bag + episode.h5 + HF push |
| `web_debug` | WebSearch/WebFetch with URLs |
| `tbd_filled` | `_TBD_` placeholders removed |
| `novelty` | Not re-suggesting from already_tried.md |

Baseline (seed): ~0.857. After 1 cycle: ~0.93. 10 cycles: 0.95+.

Flags:

| Flag | Default | Effect |
|---|---|---|
| `--cycles N` | 10 | OpenEvolve iterations |
| `--note "…"` | empty | Free-text context |
| `--dry-run` | off | Gather context and exit |
| `--no-shim` | off | Skip auto-start of claude-shim |

When to invoke: same skill failed ≥5 times in the last hour;
postmortem proposals rejected by low-executor; mid-corrector firing
amends with no behavior change; you're about to write a debug plan
by hand.

Auto-trigger planned: counter in `low-executor` on
`evt.attempt.failure` keyed by `spec.skill` that spawns `harness oe
stuck --cycles 10` at 5.

## Stuck-recovery skill — generic

`~/skills/stuck_recovery/` is a generic "if motion stalled, back up +
reassess + retry" wrapper. Composes any caller-supplied motion
callable + validation callable; narrates honestly; escalates speed and
duration each retry. Orchestrator-agnostic — composes callables only.
Distinct from `vlm_depth_guide` which addresses arm-EE-stall via
Cartesian correction from a VLM.

## See also

- `oe-skills/<project>/README.md` — project-local READMEs
- `vendor/openevolve/README.md` — upstream OpenEvolve docs
- `contracts/bt.schema.json` — authoritative BT JSON schema
- `contracts/channels.yaml` — channel shape reference
- `pylib/harness/bt_compile.py` — JSON-to-py_trees compiler
- `cmd/learn/oe_gather_context.py` — stuck-context-gather helper
