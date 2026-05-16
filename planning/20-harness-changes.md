# 6. Phase 1 — `~/.learning-harness` changes

Goal of Phase 1: the entire scaffolding stands up and runs end-to-end with **stub sensors and stub robot**. Phase 2 is "now make it talk to the real robot."

```
.learning-harness/
├── planning.md                         ← this doc
├── README.md                           ← already exists
├── setup.sh                            ← already wires installer; we add `harness exp` etc.
├── bin/harness                         ← extended w/ new subcommands
├── lib/                                ← existing bootstrap (untouched)
├── control/                            ← NEW. Python package. Importable as `harness.control`.
│   ├── pyproject.toml
│   ├── harness_control/
│   │   ├── __init__.py
│   │   ├── schemas.py                  ← pydantic models (Observation, Action, Plan, Trial, …)
│   │   ├── bus.py                      ← thin redis pub/sub wrapper (json, glob subscribe)
│   │   ├── shm.py                      ← /tmp/harness-shm/ writer + reader helpers
│   │   ├── executor.py                 ← FastExecutor: 10 Hz loop, calls LocalLLM (stub)
│   │   ├── planner_claude.py           ← Slow planner: emits ExperimentPlan via Anthropic SDK
│   │   ├── planner_stub.py             ← deterministic fake planner for offline tests
│   │   ├── trial_runner.py             ← orchestrates reset → go → stop, owns trial state
│   │   ├── episode_writer.py           ← writes innate-os-compatible .h5 + metadata.json
│   │   ├── sensors_fake.py             ← canned obs publisher for stub mode
│   │   ├── robot_fake.py               ← consumes act.* and prints; for stub mode
│   │   ├── llm_local.py                ← LocalExecutorLLM ABC + OllamaClient + EchoStub
│   │   ├── llm_cloud.py                ← Anthropic client wrapper w/ prompt caching
│   │   ├── cloud_clients/
│   │   │   ├── vla_stub.py             ← returns identity action
│   │   │   ├── vlm_stub.py             ← returns empty detection list
│   │   │   └── pose_stub.py            ← returns zero pose
│   │   └── runner.py                   ← CLI entrypoint (`python -m harness_control …`)
│   └── tests/                          ← pytest, runs entirely on stubs
├── evolution/                          ← NEW. Claude-driven outer loop.
│   ├── harness_evolution/
│   │   ├── consolidate.py              ← reads episodes, scores, picks keepers
│   │   ├── propose_skill.py            ← Claude generates skill code diff
│   │   ├── branch_manager.py           ← git ops in innate-os
│   │   ├── pr_agent.py                 ← gh CLI wrapper for PRs
│   │   ├── eval.py                     ← run N-trial eval on a checkpoint
│   │   └── policies.py                 ← branch / merge / kill rules
│   └── tests/
├── logging/                            ← NEW. Episode + run logging.
│   ├── harness_logging/
│   │   ├── schema.json                 ← JSON-Schema for every log line (§8.7)
│   │   ├── writer.py                   ← jsonl writer + rotation
│   │   ├── wandb_sink.py               ← W&B run wrapper (stub if no key)
│   │   ├── hf_sink.py                  ← HF dataset push (stub if no token)
│   │   ├── rosbag_sink.py              ← upload .mcap → B2/S3/HF LFS
│   │   └── tee.py                      ← subscribe to evt.log, write to all sinks
│   └── tests/
├── agents/                             ← NEW. Templates + registry for harness-side agents.
│   ├── templates/
│   │   ├── planner_agent.py.j2
│   │   ├── evaluator_agent.py.j2
│   │   ├── consolidator_agent.py.j2
│   │   └── _manifest.yml.j2
│   ├── registry.yml                    ← list of named agents + their manifests
│   └── README.md                       ← rules (§11)
├── runs/                               ← per-experiment data dirs
│   └── <exp_id>/
│       ├── plan.json
│       ├── trials/<n>/{trial.json, frames/, replan/, log.jsonl}
│       ├── episodes/<n>.h5             ← copies promoted from innate-os/skills/<name>/
│       ├── eval.json
│       └── summary.md
├── state/
│   ├── refs.conf                       ← existing
│   ├── mounts.conf                     ← existing
│   ├── experiments.sqlite              ← NEW. Index of all runs, branches, success rates.
│   └── secrets/                        ← gitignored. wandb key, hf token, b2 creds.
└── share/                              ← existing; we'll add skills for agent creation
    └── skills/
        └── create-agent/SKILL.md       ← Claude follows this to mint a new agent
```

### 6.1 New CLI surface

Add to `bin/harness`:

```
harness loop run [--stub]                start fast executor loop (defaults to stub mode)
harness loop sensors [--stub]            start sensor publisher (fake or via bridge)
harness loop robot [--stub]              start action consumer (fake or via bridge)
harness exp plan <skill> --n 50          run Claude planner; write plan.json
harness exp run <plan.json>              execute a planned batch end-to-end
harness exp eval <run_id> --n 20         run an evaluation pass on the current best
harness exp summarize <run_id>           Claude consolidates → summary.md + proposal
harness evo branch new <skill>           create skill/<name>/exp-<ts> branch in innate-os
harness evo branch promote <branch>      open PR if eval beats baseline by threshold
harness evo branch reap                  delete stale branches per retention policy
harness log push <run_id>                push to W&B + HF + bag storage
harness agent new <type> <name>          generate agent from template
harness agent list                       list registered agents
```

### 6.2 Python dependencies (Phase 1)

Pinned in `control/pyproject.toml`:

- `redis>=5`
- `pydantic>=2`
- `numpy`, `h5py`, `Pillow`, `opencv-python-headless`
- `anthropic` (slow tier; only used when key is set)
- `httpx` (cloud client stubs)
- `wandb` (optional, lazy import)
- `huggingface_hub` (optional, lazy import)
- `gitpython` (branch manager)
- `typer` or `argparse` for CLI

Install via a project venv at `~/.learning-harness/control/.venv`, activated by `harness loop *`. No system Python pollution.

### 6.3 What's stubbed vs real in Phase 1

- **Real:** schemas, bus, shm, episode writer, trial runner, branch manager, episode log writers, W&B sink, HF sink, fake sensors, fake robot, Claude planner (uses real Anthropic API if key present), CLI.
- **Stub:** LocalExecutorLLM (echo), VLA/VLM/Pose cloud clients, rosbag uploader (writes path only, no upload).
- **Not in Phase 1 at all:** any ROS dependency, real bridge to robot, real training trigger.

You can run `harness exp run` against a stub robot end-to-end and get an `episodes/*.h5` plus an `evolution/propose_skill.py` diff written. That's the Phase 1 acceptance test.

---

