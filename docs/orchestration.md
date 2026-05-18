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
│   ├── skill "ingest-daemon"        ──→  low-ingest serve (subscribes to *, dispatches per routes.yaml)
│   │
│   ├── subtree "trial-loop"          → subtrees/trial-loop.json
│   │       retry(n=3):
│   │         sequence:
│   │           bus_emit: evt.trial.iter
│   │           subtree: ground-state
│   │           bus_emit: ctl.trial.start
│   │           bus_emit: ctl.trial.go
│   │           wait: settle
│   │           bus_emit: ctl.trial.stop
│   │           bus_emit: trial.iter.end
│   │
│   └── subtree "janitor"             → subtrees/janitor.json
│           retry(n=1M):
│             sequence:
│               wait_seconds: 3600
│               bus_emit: janitor.cycle.start
│               push_and_prune:  min_age_s=3600, require_confirm=true,
│                                max_per_tick=8, delete_h5_on_failure=true
│               bus_emit: janitor.cycle.done
│
└── bus_emit "evt.root.done"
```

## Why `success_on_one` on the parallel

The three siblings have different terminal expectations:

- **ingest-daemon** is the bus router. Designed to run forever; only exits on SIGTERM.
- **trial-loop** is `retry(n=3)`. After the 3rd failed iteration the retry returns FAILURE; if iterations succeed and the outer Sequence walks off the end of children, that's not how this tree is currently shaped (the retry wraps a single sequence and re-enters). In practice this subtree runs for as long as you want the bot to keep trialing.
- **janitor** is `retry(n=1000000)`. Effectively infinite — the inner sequence (wait_seconds → push_and_prune → narrate) loops by design.

`success_on_one` means: the whole `parallel` returns SUCCESS as soon as *any one* child terminates with SUCCESS. In practice you SIGTERM the runner and everything stops; the policy is just a tidy completion path if you ever want one child to define "done."

## The trial-loop subtree

`subtrees/trial-loop.json`. One iteration:

1. **Announce** — `bus_emit evt.trial.iter`
2. **Ground state** — `subtree observe-once` so the trial knows the bot's starting condition
3. **`ctl.trial.start`** — routed (per `routes.yaml`) to `log-stream` (opens `runs/<exp>/trials/<id>/`), `bag-recorder` (spawns ros2 bag), `if-no-plan: high-planner` (one-shot planner invocation when `runs/plans/<exp>.json` is empty)
4. **`ctl.trial.go`** — routed to `log-stream` only; this is when the actual skill chain would fire (today: just a `wait` placeholder)
5. **`wait` settle** — placeholder for the real per-trial skill chain
6. **`ctl.trial.stop`** — routed to `log-stream` (finalize sidecars + h5), `bag-recorder` (SIGINT + wait for bag.READY), `high-postmortem` (writes summary/proposal/diff), `episode-close` (waits for postmortem + bag, writes index.json, narrates `episode.push.deferred`)
7. **`evt.episode.close.request`** — terminal marker

**Today this subtree is a placeholder** — step 5 is `wait` ticks instead of a real skill chain. The structure is right; the work goes inside that `wait`. The natural next step is to swap `wait` for the trial-specific subtree that the high-planner emits.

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

A real trial-iteration looks like:

```
sequence "trial-N":
  - subtree observe-once
  - skill reset
  - bus_emit ctl.trial.start (with trial_id, exp_id)
  - subtree per-trial-skill-chain      ◀────── you write this
  - bus_emit ctl.trial.stop
  - subtree wait-for-stop-fanout       ◀────── waits for log-stream + bag-recorder + postmortem
```

The HIGH planner generates `per-trial-skill-chain` as the `skill_chain` field of a `TrialSpec`. Today there's no auto-conversion from TrialSpec → subtree JSON — that's the bt-author Phase B job.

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
