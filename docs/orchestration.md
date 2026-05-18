# The root orchestration tree

`learning-harness/root.json` — the tree `harness start` runs by default.

## The shape

```
root.json (sequence)
│
├── bus_emit "evt.root.start"
│
├── subtree "ground-state"           → subtrees/observe-once.json
│       sequence:
│         skill: observe
│         bus_emit: evt.observe.done
│
├── parallel "orchestrate-and-loop"  (policy: success_on_one)
│   │
│   ├── skill "ingest-daemon"        ──→  low-ingest serve (psubscribe *, dispatches per routes.yaml)
│   │
│   ├── subtree "trial-loop"          → subtrees/trial-loop.json  (v3-event-driven)
│   │       retry(n=3):
│   │         sequence:
│   │           bus_emit  ctl.task.set    (color + crate_xyz; signals continuous planner)
│   │           bus_emit  ctl.trial.start (log-stream + bag-recorder open the trial)
│   │           bus_emit  ctl.trial.go
│   │           selector:                  (wait for completion OR timeout)
│   │             bus_wait ctl.task.complete (match: focus=yellow, timeout=900 ticks)
│   │             always_success           (timeout fallback — closes the trial cleanly)
│   │           bus_emit  ctl.trial.stop
│   │           bus_emit  evt.log episode-close-req
│   │
│   ├── subtree "janitor"             → subtrees/janitor.json
│   │       retry(n=1M):
│   │         sequence:
│   │           wait_seconds: 3600
│   │           bus_emit: janitor.cycle.start
│   │           push_and_prune:  min_age_s=3600, require_confirm=true,
│   │                            max_per_tick=8, delete_h5_on_failure=true
│   │           bus_emit: janitor.cycle.done
│   │
│   └── subtree "harvest"             → subtrees/harvest.json
│           retry(n=1M):
│             sequence:
│               wait_seconds: 900     (15-min gate)
│               skill data-harvester  (extracts YOLO crops + grasp samples)
│
└── bus_emit "evt.root.done"
```

**The BT does NOT call blocking pick/arm skill leaves.** Instead it
emits small bus messages and `bus_wait`s on the continuous planner's
response. The continuous services (`task_filter_node`, `task_supervisor`,
`sampling_controller`, `base_explore`, `vlm_depth_guide`, `goal_router`
+ the cloud nodes) run forever as peers; the BT is the conductor, not
the orchestra.

## Why `success_on_one` on the parallel

The three siblings have different terminal expectations:

- **ingest-daemon** is the bus router. Designed to run forever; only exits on SIGTERM.
- **trial-loop** is `retry(n=3)`. After the 3rd failed iteration the retry returns FAILURE; if iterations succeed and the outer Sequence walks off the end of children, that's not how this tree is currently shaped (the retry wraps a single sequence and re-enters). In practice this subtree runs for as long as you want the bot to keep trialing.
- **janitor** is `retry(n=1000000)`. Effectively infinite — the inner sequence (wait_seconds → push_and_prune → narrate) loops by design.

`success_on_one` means: the whole `parallel` returns SUCCESS as soon as *any one* child terminates with SUCCESS. In practice you SIGTERM the runner and everything stops; the policy is just a tidy completion path if you ever want one child to define "done."

## The trial-loop subtree

`subtrees/trial-loop.json` (`tree_id: subtree/trial-loop/v3-event-driven`).
One iteration:

1. **Set task** — `bus_emit ctl.task.set` with `{color, shape, prompt,
   crate_xyz}`. `goal_router` bridges this to ROS `/task/prompt` so
   `task_filter_node` reparses its focus at runtime. `task_supervisor`
   also reads it via redis to align its color-cycle.
2. **`ctl.trial.start`** — routed (per `routes.yaml`) to `log-stream`
   (opens `runs/<exp>/trials/<id>/`), `bag-recorder` (spawns ros2 bag),
   `if-no-plan: high-planner` (one-shot planner invocation when
   `runs/plans/<exp>.json` is empty).
3. **`ctl.trial.go`** — routed to `log-stream` only; marks "now the
   continuous planner should be working on this trial."
4. **Wait for completion** — `bus_wait ctl.task.complete` with
   `match: {focus: <color>}` and `timeout_ticks: 900` (≈90s at 10Hz).
   The continuous planner (`task_supervisor`) emits this when its
   timeout-driven cycle decides the focus is done. Wrapped in a
   selector with `always_success` so wall-clock timeouts still close
   the trial cleanly rather than failing the whole retry.
5. **`ctl.trial.stop`** — routed to `log-stream` (finalize sidecars +
   h5), `bag-recorder` (SIGINT + wait for bag.READY),
   `high-postmortem` (writes summary/proposal/diff), `episode-close`
   (waits for postmortem + bag, writes index.json, optionally pushes to
   HuggingFace).
6. **`evt.log episode-close-req`** — terminal marker.

**The actual perception + planning + control happens entirely outside
this subtree** — in the long-running continuous services. The BT just
signals "go work on this focus" and waits to be told "done." If you
want to author a new trial behavior, do it by adding/refining a
continuous service (e.g. a new state-machine in task_supervisor), not
by stuffing skill leaves into this subtree.

## The janitor subtree

`subtrees/janitor.json`. Plumbing for the hourly disk-management loop.

```
retry(n=1_000_000):
  sequence:
    wait_seconds 3600         # hourly gate (wall-clock, tick-rate independent)
    bus_emit  janitor.cycle.start
    push_and_prune            # the load-bearing leaf
    bus_emit  janitor.cycle.done
```

The `push_and_prune` leaf does the actual work — see [`hf-and-disk.md`](hf-and-disk.md) for the per-phase contract.

## Where to put trial-specific work

**Not in the BT.** Trial behavior lives in the continuous services. To
change how a trial runs:

- Different focus color or shape → emit a different `ctl.task.set`
  payload from the BT (or override at runtime via
  `redis-cli publish ctl.task.set '{"color":"red"}'`).
- Different completion semantics → change `task_supervisor` (when it
  decides to emit `ctl.task.complete`).
- Different stuck-recovery policy → change `vlm_depth_guide` (when it
  decides the EE is stalled and what correction to propose).
- Different approach trajectory → change `sampling_controller` (MPPI
  knobs: rollout horizon, noise sigma, smoothness weight) or its SEARCH
  poses.
- Different perception focus → change `task_filter_node`'s VLM tick or
  the heuristic prefilter.

The BT remains the simple, schema-validated, LLM-editable signaler.
That separation of concerns is the whole point of the continuous-planner
architecture: small messages between large, durable services.

## Editing root without breaking it

Three rules:

1. **Don't break the parallel.** The three siblings (ingest, trial-loop, janitor) all need to be present and survive at least one tick. Adding a fourth sibling is fine; removing one disables that capability.
2. **Subtree paths are relative to the parent file's directory.** `root.json` referencing `subtrees/foo.json` resolves to `learning-harness/subtrees/foo.json`. Move `root.json` and the paths must follow.
3. **Validate before launch.** `harness bt validate learning-harness/root.json` catches schema breaks; the compile pass catches cycles / missing subtrees / unknown leaf types.

## Smoke vs. real

| Tree | What it proves | Bot required? |
|---|---|---|
| `smoke-root.json` | Engine ticks, subtree expansion works, bus emits land | No |
| `root.json` | Full orchestration + janitor cycle | Yes (or partial — observe will time out without obs_bridge) |

```sh
harness start --smoke    # smoke-root.json
harness start            # root.json (default)
harness start --tree <other.json>
```
