<!--
  initial_program.md — seed plan for `harness oe run plan`.
  OpenEvolve will iteratively rewrite this document, scored by evaluator.py.
  The plan describes how C++ behavior trees integrate with the
  learning-harness, ~/skills, ~/agents, and the innate-os robot OS so
  that Codex/OpenEvolve can author BTs and the harness can orchestrate them.
-->

# Behavior-Tree Orchestration Plan (seed)

## 1. Goal

Make the robot's behavior orchestrated by **behavior trees**:

- A single **orchestrator BT** chooses which skill to run.
- Each long-running skill is itself a **sub-tree** (retry / fallback / parallel).
- Trees are **adjustable at runtime** — voice input or operator commands
  swap sub-trees in and out without restarting the stack.
- Codex/OpenEvolve **authors and evolves** trees; the harness **executes, evaluates,
  and replaces** them based on success / failure metrics.

## 2. Existing pieces (do not duplicate)

- `~/skills/behavior-tree-runner/skill.py` — Python tick engine. JSON tree format
  validated against `~/.learning-harness/contracts/bt.schema.json`.
  Supports `sequence`, `selector`, `parallel`, `retry`, `inverter`,
  `timeout`, plus `skill`, `bus_emit`, `llm_decision` leaves.
- `~/agents/high-planner/agent.py` — already emits TrialSpec plans;
  will emit `bt.json` trees instead.
- `~/agents/high-postmortem/agent.py` — proposes JSON Patch diffs
  against a tree after each trial (proposal.diff sidecar).
- `~/.learning-harness/contracts/{channels.yaml,events.yaml,routes.yaml}`
  — bus topology. `evt.log` is the canonical envelope, narration goes
  to `swarm.narration.{text,numeric}`.
- `~/innate-os/realtime_speech.py` + `inputs/` — voice input is already wired.
- The existing Bluetooth provisioner package is unrelated to behavior-tree
  execution; the new BT package must use a distinct name
  (`maurice_behavior_trees`).

## 3. Architecture

```
voice / app / agent
        |
        v
+--------------------+      +----------------------+
| orchestrator-bt    | ---> | sub-skill BT (try N) |
| (selects skill)    |      | retry/fallback       |
+--------------------+      +----------------------+
        |                              |
        v                              v
  ~/skills/behavior-tree-runner   --->   /execute_skill action
  (Python tick loop)          (innate-os/skills_action_server)
```

- The Python `behavior-tree-runner` ticks JSON trees at 10 Hz.
- A new **ROS 2 package `maurice_behavior_trees`** (C++,
  BehaviorTree.CPP) ticks the same JSON shape inside the ROS graph
  so we can call controllers (`/cmd_vel`, MoveIt actions, Nav2 BT
  client) directly from leaves.
- The two engines share the schema; a tree can run in either depending
  on whether its leaves are `skill` (Python action call) or
  `ros_action` (DDS action client).

## 4. Tree taxonomy

- **Orchestrator trees** — top-level selector across known skills.
  Branches gated by `condition` leaves on voice intent / state.
- **Sub-skill trees** — what one skill does (e.g. `pick_object`:
  approach → grasp → retreat with retries).
- **Data-collection trees** — wrap a skill with `record_topics` start
  and `stop` leaves and a `repeat N` decorator to gather training data.
- **Online-execution trees** — same shape as data-collection but
  feed live metrics to `mid-corrector` for in-flight amends.

## 5. Evolution loop

1. `high-planner` emits `tree.json` for a trial.
2. `behavior-tree-runner` (Py or C++) ticks it; every leaf emits
   `bt.tick { tree_id, tick, status, leaf }` on `evt.log`.
3. `low-executor` publishes leaf success/failure metrics to
   `swarm.narration.numeric`.
4. On trial close, `high-postmortem` writes `proposal.diff` (JSON Patch
   against the tree) and `summary.md`.
5. Periodically, `harness oe run bt-evolve` rewrites the tree
   from N parents — scored by the same trial telemetry.

## 6. Voice / runtime switching

- `inputs/example-microphone.py` publishes `swarm.intent` events.
- An `intent_switch` leaf in the orchestrator selects the active
  sub-skill subtree.
- Live BT swap happens by writing a new `tree.json` to the bus on
  `ctl.bt.swap` — behavior-tree-runner reloads at the next tick boundary.

## 7. Milestones

1. Land the `maurice_behavior_trees` ROS 2 package skeleton + colcon build.
2. Implement a `ros_action` leaf in behavior-tree-runner that calls Nav2 / MoveIt.
3. Wire `swarm.intent` -> `intent_switch` leaf.
4. Add `harness bt evolve <project>` invoking `harness oe run`.
5. Run a 100-iteration evolution on a stuck-recovery tree against
   recorded rosbags and compare with the existing handwritten one.

## 8. Failure modes & how we know

- **Schema-invalid trees** → behavior-tree-runner exit 3; postmortem refuses to
  propose against an unparseable tree.
- **Leaf raises** → that node returns FAILURE; `bt.leaf_exception` event.
- **Loop forever** → `--max-ticks` enforced at the runner; exit 2
  becomes a trial FAILURE the planner sees.
- **Conflicting amends** → `mid-corrector` `bt_subtree_swap` op is rejected
  if the swapped subtree fails schema validation.
