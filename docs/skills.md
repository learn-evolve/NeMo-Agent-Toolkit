# Skills reference

Every skill lives at `~/skills/<name>/` with the canonical layout:

```
~/skills/<name>/
├── SKILL.md           # frontmatter + Success/Failure/Metrics docstring contract
├── skill.py           # single-file entry point
├── success/           # exemplar dirs — populated by the orchestrator on close
└── failure/
```

`harness skills list` shows everything discoverable. `harness test-cycle` smoke-tests imports, --help, docstring markers, and `serve_smoke` (subscribes to `swarm.narration.text` and confirms each agent's startup narration is heard).

Per-skill status table:

| Skill | Status | Tier | Invoked by |
|---|---|---|---|
| `bag-recorder` | real | LOW | low-ingest in_thread on `ctl.trial.{start,stop}` |
| `bt-author` | **stub** (v1) | LOW | Bus request on `ctl.bt-author.request` |
| `bt-runner` | real | LOW | `harness start`, `harness bt run`, or as a `skill` leaf inside trees |
| `episode-close` | real | LOW | low-ingest in_thread on `ctl.trial.stop` |
| `log-stream` | real | LOW | low-ingest in_process on `obs.*`, `act.*`, `evt.*`, `ctl.trial.*`, `ctl.plan.*` |
| `low-executor` | partial (validator real, ROS bridge stubbed) | LOW | low-ingest in_process on `ctl.plan.amend` |
| `low-ingest` | real | LOW | The "ingest-daemon" leaf in `root.json`'s parallel — runs forever |
| `observe` | real | LOW | `harness observe` or as a `skill` leaf |
| `online-planner` | real (twist only — joint/cart stubbed) | LOW | `harness plan online` or as a `skill` leaf |
| `reset` | real | LOW | `harness reset` or as a `skill` leaf |
| `pick_block` | real | LOW (innate-os primitive) | Direct skill leaf in trees |
| `stuck_recovery` | real | LOW | Wrap-style composition in a recovery subtree |

## Detail

### `bag-recorder`

Records a ROS2 bag per trial. **The complete contract:** [`hf-and-disk.md`](hf-and-disk.md).

```sh
python3 ~/skills/bag-recorder/skill.py start  --trial-dir <dir>
python3 ~/skills/bag-recorder/skill.py stop   --trial-dir <dir>
python3 ~/skills/bag-recorder/skill.py status --trial-dir <dir>
```

Bus: subscribes to `ctl.trial.start` (spawn) and `ctl.trial.stop` (SIGINT + wait for `bag.READY` marker). Skips cleanly with `bag.skipped reason=no_ros2` if ros2 isn't sourced.

### `bt-author` *(v1 stub)*

Meta-refine loop for behavior trees. Subscribes to `ctl.bt-author.request`, returns a JSON Patch on `ctl.bt-author.reply` keyed by `corr_id`. v1 emits the empty patch `[]` (no-op) so the round-trip can be tested end-to-end without API spend. v2 will wire Claude Haiku for nudges and Opus for structural rewrites.

```sh
python3 ~/skills/bt-author/skill.py serve   # long-lived
python3 ~/skills/bt-author/skill.py once    # one reply then exit
```

Request payload:
```json
{
  "corr_id": "...",
  "tree": { /* full JSON tree */ },
  "goal": "1-2 sentences describing the refinement intent (often proposal.md)",
  "model": "claude-haiku-4-5"
}
```
Reply payload: `{corr_id, patch, rationale, model_used}` where `patch` is an array of RFC-6902 ops.

### `bt-runner`

Tick-based behavior tree engine. Loads a JSON tree (validated against `contracts/bt.schema.json`), compiles to a py_trees graph via `pylib/harness/bt_compile.py`, ticks at fixed rate. See [`bt-authoring.md`](bt-authoring.md).

```sh
harness bt validate <tree.json>
harness bt run <tree.json> [--max-ticks N] [--tick-hz HZ] [--trace]
harness bt apply-patch <tree.json> <patch.json> [--out PATH]
harness bt respond [--once] [--model NAME]   # stub responder for llm_decision leaves
```

The skill is a thin (~411 LOC) wrapper around `bt_compile`. The 825-LOC homegrown engine was retired; py_trees 2.4 is the actual runtime.

### `episode-close`

Finalize a trial dir on `ctl.trial.stop`. See [`hf-and-disk.md`](hf-and-disk.md) for the deferred-vs-per-trial mode toggle.

```sh
python3 ~/skills/episode-close/skill.py close <trial-dir>
HARNESS_HF_PUSH_PER_TRIAL=1 python3 ~/skills/episode-close/skill.py close <trial-dir>
```

### `log-stream`

The only on-disk logger. Subscribes to obs.*, act.*, evt.*, ctl.trial.*, ctl.plan.* and writes the canonical 9-file trial layout into `runs/exp-<id>/trials/<id>/`:

```
trial.json        # spec + outcome (write on trial_open / trial_close)
log.jsonl         # all evt.log entries
actions.jsonl     # all act.cmd publishes
narration.jsonl   # swarm.narration.text + .numeric
annotations.jsonl # evt.annotate (LLM CoT streams)
chunks.jsonl      # action chunks (when used)
plan_history.jsonl
llm_traces.jsonl
episode.h5        # tick-level proprio + action + qpos arrays (lazy on first obs.*)
```

**Nothing else writes to the trial dir directly**, except `bag-recorder` (adds `bag/`), `high-postmortem` (writes summary.md / proposal.md / proposal.diff), and the janitor markers.

### `low-executor`

Validates `ctl.plan.amend` proposals against the `PlanAmend` JSONSchema in `contracts/events.yaml` and publishes `ctl.plan.applied` or `ctl.plan.rejected`. The ROS bridge half (forward `act.cmd` to ROS topics) is currently stubbed — see `contracts/policy.defaults.yaml#executor` for the schema ref it enforces.

### `low-ingest`

The 3-tier orchestrator. `psubscribe("*")` on Redis, classify each message against `contracts/routes.yaml`, fan out to matching skills/agents.

Three target modes:
- `in_process` — synchronous call to `skill.handle(channel, payload)` in the ingest thread (use for cheap, sync skills: log-stream, low-executor).
- `in_thread` — spawn a worker thread per call (use for skills with blocking IO: episode-close, bag-recorder).
- `subprocess` — spawn the agent's `serve` mode (use for HIGH/MID agents).

Maintains streak counters: `on-streak: {count: 5, target: high-skill-author}` fires after 5 consecutive `evt.attempt.failure`. Also: `on-streak: {count: 3, target: high-planner}` on `ctl.plan.rejected`. And `if-no-plan: high-planner` on `ctl.trial.start` if `runs/plans/<exp>.json` is empty.

```sh
harness learn start   # spawns low-ingest as the orchestrator daemon
# or (in the BT)
{"type": "skill", "skill": "low-ingest", "args": ["start"], "timeout_s": 86400}
```

### `observe`

One-shot read of the latest obs_bridge state. Returns proprio + last camera frames + obs.ready freshness. Read-only.

```sh
harness observe
# or
python3 ~/skills/observe/skill.py --timeout 2.0
```

### `online-planner`

Online point-to-point planner. Given current pose and a goal, computes one step toward the goal and publishes a single Action on `act.cmd`. Replans every tick from fresh observations. Twist (base) is implemented; joint and cartesian goals are stubbed pending `obs_bridge` arm-action bridging (see `INTERFACING.md §7.1`).

```sh
python3 ~/skills/online-planner/skill.py --goal-base '{"x":1.0,"y":0,"yaw":0}' --until-done
```

### `reset`

Reset the bot via `obs_bridge`: publishes `ctl.reset.request`, waits for `obs.ready`, captures a single grounding snapshot — robot proprio, both cameras, obs_bridge channel health, stack status — to `state/snapshots/<UTC-iso>.json`. Use when starting a new agent, recovering from an interrupt, or before issuing the first `act.cmd`.

```sh
harness reset
```

### `pick_block`

Innate-os primitive: picks a colored block off the work surface using `maurice_arm_planner` (CHOMP backend) + color-blob perception. `--color {yellow,red,blue,green,orange}`.

### `stuck_recovery`

Generic "if motion stalled, back up + reassess + retry" loop. Wraps any motion-attempt callable with caller-supplied validation, narrates honestly, escalates speed/duration each retry. Orchestrator-agnostic — composes callables only.

## Adding a new skill

```sh
harness skills new <name>           # scaffolds ~/skills/<name>/{SKILL.md, skill.py, success/, failure/}
$EDITOR ~/skills/<name>/skill.py    # write the skill
harness test-cycle --only <name>    # smoke check
```

The SKILL.md docstring **must** contain `Success:`, `Failure:`, and `Metrics:` markers — `test-cycle` rejects skills that don't. See any existing skill's SKILL.md for the template.

If the skill needs to be reachable from low-ingest (called from a bus channel), register it in `contracts/routes.yaml`:

```yaml
routes:
  "ctl.my.channel":
    - my-skill

targets:
  my-skill: { kind: skill, name: my-skill, mode: in_thread }
```

And expose a top-level `handle(channel, payload)` function in `skill.py` — that's what low-ingest calls.
