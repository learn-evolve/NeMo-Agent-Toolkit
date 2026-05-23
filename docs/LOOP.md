# Learning and Refinement Loop

## Current Loop

The active loop is file- and bus-driven:

1. A BT or operator emits a task on Redis.
2. Continuous services and skills perform the work.
3. Trial lifecycle events produce a structured run directory.
4. Postmortem/authoring agents or OpenEvolve projects inspect the result.
5. Generated outputs land as markdown, proposed BT JSON, or patch artifacts.
6. Tests and validators decide whether anything is safe to promote.

The harness is designed so generated text is not the same thing as execution
authority.

## Trial Lifecycle

Expected lifecycle events:

```text
ctl.trial.start
ctl.trial.go
ctl.task.set
evt.task.progress
ctl.task.complete
ctl.trial.stop
ctl.trial.result
```

The exact subset depends on the tree and services running. Trial artifacts
land under `runs/`.

## Per-Skill Eval Cycle

Running parallel to the trial loop, each skill carries its own evaluator:

```text
~/skills/<name>/eval/{scenarios,expected}.yaml
  -> harness skill-eval run <name>           (driven by _skill_eval)
  -> runs/_skill_eval/<name>/<ts>/report.md + frames/
  -> append one record to ~/skills/<name>/lessons.jsonl
  -> (if HARNESS_HF_OFF=0) hf_eval_push -> HF manifest keyed by ISO datetime
  -> harness ingest bundle <name>             (report + lessons + skill source)
  -> Codex/Claude reads bundle -> suggested patch (lands in proposed/)
```

The mid-corrector reads `lessons.jsonl` on each tick, so the trial loop and
the eval loop converge on the same per-skill memory. `high-skill-author`
refuses to land any new skill without an `eval/` starter; see `AGENTS.md`.

## Behavior-Tree Refinement

The BT refinement path is:

```text
trial failure
  -> logs/postmortem/proposal
  -> bt_refine_bridge or manual review
  -> proposed tree under trees/proposed/
  -> harness bt validate
  -> uv run pytest
  -> manual promotion
```

`bt_refine_bridge` is supervised as a continuous service when available. It
must not auto-promote unvalidated output unless explicitly configured and
bounded.

## OpenEvolve Projects

`oe/` contains deterministic-rubric OpenEvolve projects:

| Project | Purpose |
| --- | --- |
| `task_prompt_refine` | Expand a raw verbal prompt into subgoals, success criteria, failures, and tool plan |
| `task_plan_synth` | Convert refined prompt plus telemetry into a short executable plan |
| `stuck` | Gather recent failures and evolve a debug plan |
| `plan` | Long-form BT architecture/plan evolution project |
| `narration` | Evaluator for narration patches across `innate-os` files |

Each project has:

```text
initial_program.*
evaluator.py
config.yaml
```

The evaluator is deterministic Python. The model proposes mutations; the
evaluator scores them.

## Does OE Use the LLM Shim?

Yes. The current implementation uses `llm-shim`.

Important details:

- `harness oe run` starts the local LLM shim before running OpenEvolve.
- `bin/llm-shim` is the compatible server.
- OE configs use `${HARNESS_OE_MODEL}` and `${HARNESS_OE_API_BASE}`.
  `harness oe` also passes model/API values through as CLI overrides.

To use a remote provider, set `LLM_SHIM_BACKEND`, `LLM_SHIM_BASE_URL`, and
`LLM_SHIM_API_KEY` in `.env`.

## Context Reading

OpenEvolve receives the candidate program and prompt artifacts through the
OpenEvolve runner. The `stuck` workflow also pre-gathers context into files so
the model does not need to discover the run layout from scratch.

Current context gathering includes:

- most recent failing trial metadata,
- tails of `log.jsonl`, `narration.jsonl`, `actions.jsonl`, `llm_traces.jsonl`,
- postmortem summaries/proposals/diffs if present,
- recent narration/log tails,
- operator note.

`pylib/harness/inventory.py` can also write broader capability context:

```python
from harness.inventory import write_full_oe_context
write_full_oe_context("/tmp/context")
```

That scan includes `/home/jetson1/skills`, `/home/jetson1/agents`,
`/home/jetson1/innate-os/skills`, `/home/jetson1/innate-os/agents`, and key
harness files.

## Recommended Promotion Gate

Before promoting generated output:

```sh
uv run pytest
harness bt validate <tree.json>
harness test-cycle --only <changed-surface>
```

For changes that can move hardware, also run a dry/smoke path first and review
the exact channels and `meta.source` fields.
