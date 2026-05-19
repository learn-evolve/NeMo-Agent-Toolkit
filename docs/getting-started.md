# Getting started

Fresh shell → running trial.

## 1. One-time install

```sh
~/.learning-harness/setup.sh        # detect → install missing CLIs → link → wire shell
source ~/.zshrc                     # adds `harness` to PATH
harness doctor                      # confirms claude + openclaw + env wired
```

`setup.sh` is idempotent.

## 2. Secrets

Drop one-line files in `state/secrets/`:

```sh
echo 'sk-ant-…' > ~/.learning-harness/state/secrets/anthropic.txt
echo 'hf_…'     > ~/.learning-harness/state/secrets/hf.txt

export ANTHROPIC_API_KEY="$(cat ~/.learning-harness/state/secrets/anthropic.txt)"
export HF_TOKEN="$(cat ~/.learning-harness/state/secrets/hf.txt)"
```

Mid-corrector + HIGH agents read `ANTHROPIC_API_KEY` (or
`HARNESS_ANTHROPIC_API_KEY_FILE`); the janitor reads `HF_TOKEN`
(or `HARNESS_HF_TOKEN_FILE`).

## 3. Bring up the stack

```sh
harness up              # redis → claude-shim → maurice_bringup → continuous services
harness status          # state table — every component should be `up`
```

`harness up` brings four groups up in dependency order:

| Group | Purpose | Skip flag |
|---|---|---|
| `redis` | The bus container (required). | — |
| `claude-shim` | OpenAI-API frontend over local Claude CLI. | `--no-claude-shim` |
| `continuous` | LOW-tier services + the ROS-side `maurice_bringup` launch. | `--no-continuous` |
| `agents` | innate-os agents (optional). | `--no-agents` |

The continuous group includes both Python skills on the bus
(`sysmon`, `low-ingest`, `voice_router`, `goal_router`,
`task_supervisor`, `base_explore`, `vlm_depth_guide`, `narrator`,
`bt-author`, `bt-runner`, `look_around_inspector`) and the
**single ROS launch** that owns every robot-side node
(`maurice_bringup.launch.py`: arm driver, both cameras,
`sampling_controller` MPPI planner, `seg_localize_track`,
`obs_bridge`, plus the cloud bridges when `with_cloud:=true`).
**Never launch the same ROS node a second time outside this launch.**

Granular control:

```sh
harness up continuous            # all LOW services + maurice_bringup
harness up goal_router           # one service by name
harness up maurice_bringup       # just the ROS group
harness down sampling_controller # stop one
harness status                   # per-component table
harness restart bt-runner        # stop+start one
```

Sampling-controller search behavior is env-overridable:

```sh
HARNESS_ARM_SEARCH_ENABLED=true HARNESS_ARM_SEARCH_IDLE_SEC=10.0 \
  HARNESS_ARM_SEARCH_DWELL_SEC=4.0 harness up sampling_controller
```

If `ros2` isn't on PATH, ROS-based services skip cleanly with a warning.
Pure-engine trees still run without ROS.

## 4. First — pure-engine smoke

No bot, no ROS, no API keys. Proves the engine, compiler, and bus.

```sh
harness start --smoke               # runs learning-harness/smoke-root.json
```

You should see `[bt-runner …]` narration on stderr and an
`evt.log smoke.done` on Redis.

## 5. Run the real orchestrator tree

```sh
harness start                       # learning-harness/root.json (default)
harness start --tree <path>         # any other tree
harness start --quiet               # silences narrator (HARNESS_NARRATOR_QUIET=1)
```

`root.json` brings up the parallel composite
`ingest-daemon ‖ trial-loop ‖ janitor ‖ harvest`. The BT signals the
continuous planner via `bus_emit ctl.task.set` / `ctl.goal.override`
and waits on `ctl.task.complete` — it never blocks on a pick/arm leaf.

## 6. Watch a trial

```sh
# Bus tail
redis-cli psubscribe 'evt.log' 'obs.proprio' 'act.cmd' 'ctl.*'

# Watch the trial dir take shape
watch -n 1 'ls -la ~/.learning-harness/runs/exp-*/trials/*/'

# When a trial closes, read the LLM-parseable summary
cat ~/.learning-harness/runs/exp-*/trials/*/index.json | \
  jq '{trial_id, skill, outcome, bag, hdf5, hf}'
```

## 7. Push something to HuggingFace manually

Hourly janitor pushes everything. To push immediately:

```sh
HARNESS_HF_PUSH_PER_TRIAL=1 \
  python3 ~/skills/episode-close/skill.py close \
  ~/.learning-harness/runs/exp-default/trials/<trial-id>
```

## CLI reference

| Group | Commands |
|---|---|
| **Lifecycle** | `setup`, `doctor`, `path`, `status`, `shell`, `install <tool>` |
| **Stack** | `up [--no-ros] [--no-continuous] [--no-agents] [<comp>]`, `down`, `restart`, `logs`, `redis`, `foxglove`, `claude-shim` |
| **Behavior trees** | `start [--smoke] [--tree PATH]`, `bt validate`, `bt run`, `bt apply-patch`, `bt respond` |
| **Skills + agents** | `skills {list,new,publish,pull,status}`, `agents-share <sub>`, `agents <sub>`, `test-cycle` |
| **Trial verbs** | `reset`, `observe`, `plan {online,offline}`, `episode close`, `hf {trial,skill,experiment,messages}` |
| **Mounts + refs** | `refs`, `mounts`, `link [--force]` |
| **OpenEvolve** | `oe list`, `oe run <project>`, `oe stuck [--cycles N]`, `oe path` |

`harness <cmd> --help` for per-subcommand detail.

## Env vars

### Top-level

| Var | Default | What it does |
|---|---|---|
| `HARNESS_ROOT` | `~/.learning-harness` | Source-of-truth path (set by env.sh). |
| `HARNESS_SKILLS_ROOT` | `~/skills` | Where skills are discovered. |
| `HARNESS_AGENTS_ROOT` | `~/agents` | Where agents are discovered. |
| `HARNESS_SKILLS_PEER_ROOT` | `~/skills.peer` | Read-only peer-bot skills clone. |
| `HARNESS_AGENTS_PEER_ROOT` | `~/agents.peer` | Same for agents. |
| `HARNESS_BOT_COLOR` | `marswhite` | Selects `${BOT_COLOR}-{skills,agents}` repos. |
| `HARNESS_DRY_RUN` | unset | If `1`, many subcommands preview without executing. |

### Bus

| Var | Default | What |
|---|---|---|
| `HARNESS_REDIS_URL` | `redis://127.0.0.1:6379/0` | Override for Sentinel/Cluster/remote test. |
| `HARNESS_REDIS_WAIT_S` | `90` | `harness up` Redis startup probe ceiling. |

### Models

| Var | Default | What |
|---|---|---|
| `ANTHROPIC_API_KEY` | — | Direct override, priority over file. |
| `HARNESS_ANTHROPIC_API_KEY_FILE` | — | Path to one-line key file. |
| `HARNESS_MID_MODEL` | `claude-haiku-4-5-20251001` | Mid-corrector model. |
| `HARNESS_MID_MAX_TOKENS` | `512` | Mid-corrector output cap. |
| `HARNESS_PLAN_AMEND_HZ` | `2.0` | Mid-corrector tick rate. |
| `HARNESS_BT_AUTHOR_MODEL` | `claude-haiku-4-5-20251001` | bt-author refinement model. |
| `HARNESS_BT_AUTHOR_TIMEOUT_S` | `45` | Per-call shim timeout. |
| `HARNESS_BT_AUTHOR_STUB` | unset | If `1`, force v1 no-op patch (offline test). |
| `VLM_SHIM_MODEL` | `claude-opus-4-7` | vlm_depth_guide model. |
| `HARNESS_VLM_MODEL` | `claude-haiku-4-5-20251001` | vlm-labeler model. |

### Claude-shim

| Var | Default | What |
|---|---|---|
| `CLAUDE_SHIM_HOST` | `127.0.0.1` | Bind host. |
| `CLAUDE_SHIM_PORT` | `11435` | Bind port. |
| `CLAUDE_SHIM_MODEL` | `claude-sonnet-4-6` | Default model when request omits one. |
| `CLAUDE_SHIM_BUDGET_USD` | `5.0` | Hard ceiling per call (`0` disables). |
| `CLAUDE_SHIM_BIN` | `claude` | Which `claude` binary to spawn. |

### HuggingFace push

| Var | Default | What |
|---|---|---|
| `HF_TOKEN` | — | Required for janitor push to actually run. |
| `HARNESS_HF_TOKEN_FILE` | — | Alternative — read from file. |
| `HARNESS_HF_NAMESPACE` | `marswhite-bot` | HF namespace. Repo id: `${ns}/skill-<skill>-episodes`. |
| `HF_REPO_OVERRIDE` | unset | Force one shared repo id. |
| `HARNESS_HF_OFF` | unset | If `1`, skip HF push (test mode). |
| `HARNESS_HF_PUSH_PER_TRIAL` | unset | If `1`, episode-close pushes immediately. |

### Bag recorder

| Var | Default | What |
|---|---|---|
| `HARNESS_BAG_RECORD` | `1` | `0` disables per-trial bagging. |
| `HARNESS_BAG_TOPICS` | (10-topic default) | Comma list or `__ALL__`. |
| `HARNESS_BAG_COMPRESS` | `zstd` | `zstd` or `off`. |
| `HARNESS_BAG_STORAGE` | `sqlite3` | `sqlite3` or `mcap`. |
| `HARNESS_BAG_STOP_TIMEOUT_S` | `15` | SIGINT-to-metadata wait. |

### Trial / orchestration

| Var | Default | What |
|---|---|---|
| `HARNESS_EXP_ID` | unset | Default exp_id when messages don't carry one. |
| `HARNESS_EPISODE_WAIT_S` | `5.0` | episode-close wait for postmortem + bag.READY. |
| `HARNESS_BT_LLM_TIMEOUT_S` | `30.0` | `llm_decision` leaf wait. |

### Data pipeline

| Var | Default | What |
|---|---|---|
| `HARNESS_DATASETS_ROOT` | `~/.learning-harness/datasets` | Override for testing. |
| `HARNESS_GRASP_SKILLS` | `pick_block,pick_socks` | Whose successes produce grasp samples. |
| `HARNESS_HARVEST_MAX_PER_TICK` | `8` | Cap per harvester tick. |
| `HARNESS_VLM_MAX_PER_TICK` | `32` | Cap per labeler tick. |
| `HARNESS_PEER_HF_NAMESPACE` | unset | Cross-bot HF harvesting (v2). |

### Stack components

| Var | Default | What |
|---|---|---|
| `CLAUDE_HOME` | `~/.claude` | Claude CLI install dir. |
| `OPENCLAW_HOME` | `~/.openclaw` | OpenClaw install dir. |
| `INNATE_OS_DIR` | `~/innate-os` | Robot OS — symlink-mounted into harness. |
| `HARNESS_CLAUDE_INSTALL_CMD` | `npm install -g @anthropic-ai/claude-code` | Override Claude installer. |
| `HARNESS_OPENCLAW_INSTALL_CMD` | `npm install -g openclaw` | Same for openclaw. |
| `FOXGLOVE_PORT` | `8765` | Foxglove bridge port. |

### Debug profiles

For development without API spend:

```sh
unset ANTHROPIC_API_KEY                # mid-corrector skips ticks (narrates anthropic_unauth once)
export HARNESS_HF_OFF=1                # janitor only writes index.json
export HARNESS_DRY_RUN=1               # many verbs preview only
export HARNESS_BT_AUTHOR_STUB=1        # bt-author returns no-op patches
```

## Where to look when something breaks

- `state/logs/stack/` — per-component logs
- `runs/exp-<id>/trials/<id>/log.jsonl` — per-trial event stream
- `runs/exp-<id>/trials/<id>/narration.jsonl` — LLM CoT + metrics
- `runs/exp-<id>/trials/<id>/index.json` — LLM-parseable summary (read first)
- [`troubleshooting.md`](troubleshooting.md) — common failure modes
