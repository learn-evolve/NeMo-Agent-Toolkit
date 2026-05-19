# learning-harness

Reproducible bootstrap for the three CLI tools used on this account:

- **claude** — `~/.claude` — Anthropic's Claude Code CLI
- **openclaw** — `~/.openclaw` — Openclaw agent runtime (gateway, plugins, discord bridge)

## Quick start (one-time setup)

```sh
# 1. Install uv (one-time; pin Python interpreter and resolve deps).
pip install --user uv

# 2. Run the bootstrap.
~/.learning-harness/setup.sh
```

Re-running is safe; every step is idempotent. The script will:

1. **Detect** which tools are already installed and report versions.
2. **Install** anything missing (skips tools that exist), then `uv sync`
   to materialize the Python env from `pyproject.toml` + `uv.lock`
   (skipped with a warning if `uv` is not on PATH).
3. **Link** `~/skills` and `~/agents` into each tool's expected path.
4. **Wire shell** by appending one `source` line to `~/.zshrc` / `~/.bashrc`.

### Python env via uv

The shared deps for everything under `~/skills/*` and `~/agents/*` are pinned
in `pyproject.toml`, locked in `uv.lock`, and resolved against the Python
version in `.python-version` (currently `3.10` to match the Jetson's
`/usr/bin/python3.10`).

```sh
cd ~/.learning-harness
uv sync                         # create .venv, install pinned deps
uv sync --group dev             # also install pytest + ruff
uv add <pkg>                    # add a new dep (updates pyproject + uv.lock)
uv run python skill.py          # run a script inside the env
```

`pylib/harness/` is intentionally NOT installed as a package — it lives on
`PYTHONPATH` via `env.sh`, per the layout convention in this repo's
`CLAUDE.md`.

## Architecture — three tiers (continuous + BT + skill-author)

The harness no longer drives the robot by composing blocking pick/arm
skill leaves inside a behavior tree. Instead, three concurrent tiers
talk to each other on the Redis bus:

```
TIER 1 — Continuous planner (the REAL planner; long-running, peer services)
  goal_router          task_supervisor      base_explore
  vlm_depth_guide      task_filter_node     sampling_controller
  perception_bridge    innate_logger        innate_uninavid
  innate_training_node

TIER 2 — BT planner (bt-runner; signals the continuous planner)
  emits:    ctl.task.set, ctl.goal.override, ctl.trial.start/go/stop
  observes: ctl.task.complete, evt.task.progress, evt.stuck.detected (bus_wait)

TIER 3 — Skill-author loop (Cloud Claude Opus; rewrites code on failure)
  evt.attempt.failure → on-streak count=1 → high-skill-author
  → writes new ~/skills/<name>/{SKILL.md, skill.py} or amends a subtree
```

The BT planner **never** calls a blocking `pick_block` / `arm_move_to_xyz`
skill. The legacy subtrees that did are quarantined under
`learning-harness/subtrees/_legacy/`. The canonical trial subtree
(`subtrees/trial-loop.json`) just emits `ctl.task.set` and `bus_wait`s on
`ctl.task.complete`.

## Run the autonomous loop end-to-end

### 1. Bring up the stack

```sh
# One command stands up everything in dependency order:
harness up         # redis → obs_bridge → continuous-planner services → agents
harness status     # per-component table

# Granular control:
harness up continuous          # just the planner tier
harness up goal_router         # one continuous service
harness up --no-continuous     # skip the planner tier
harness down continuous        # stop the planner tier

# Claude CLI shim (OpenAI-compatible front for the `claude` CLI; no API key):
harness claude-shim status     # if "down", → `harness claude-shim up`

# 3-tier orchestrator (low-ingest):
harness learn start            # idempotent; reports `up pid=<N>` if already running

# Watch every stream in one tmux:
~/innate-os/scripts/launch_harness_tmux.sh
```

### 2. Run the root BT

```sh
harness start                  # default tree: learning-harness/root.json
# or with a long horizon + per-tick trace:
harness start --max-ticks 200000 --trace
```

The BT:
1. `observe-once` — captures ground state.
2. `parallel`: `low-ingest` daemon ‖ `trial-loop` ‖ `janitor` ‖ `harvest`.
3. `trial-loop` (`subtrees/trial-loop.json`, `v3-event-driven`):
   `bus_emit ctl.task.set` → `bus_emit ctl.trial.start/go` →
   `bus_wait ctl.task.complete` (selector with `always_success` fallback so
   timeouts close the trial cleanly) → `bus_emit ctl.trial.stop` →
   `bus_emit evt.log episode-close-req`. **No blocking skill leaves.**
4. The continuous services pick up `ctl.task.set` (via goal_router's
   bridge to ROS `/task/prompt`) and drive perception, planning, and the
   base concurrently.
5. Each `evt.attempt.failure` fires `high-skill-author` (on-streak count=1,
   see `contracts/routes.yaml`).
6. Each `ctl.trial.stop` fires `episode-close` which writes
   `runs/<trial>/` (episode.h5 + 8 JSONL sidecars) and pushes to
   HuggingFace (set `~/.cache/huggingface/token`).

### 3. Manually invoke the author (for testing the autonomy plumbing)

```sh
redis-cli publish ctl.agent.high-skill-author.invoke '{
  "channel":"manual",
  "payload":{"task":"<describe what you want it to compose>",
             "trial_id":"<optional>"}}'
```

The author parses the live inventory of available primitives
(`~/skills/*/SKILL.md`, `~/agents/*/AGENT.md`, `~/innate-os/skills/*.py`
docstrings) plus the most recent trial dir + harness logs in
`runs/_logs/`, then calls Claude via the local shim. Output written to
`subtrees/<name>.json` or `~/skills/<name>/{SKILL.md,skill.py}`.

### 4. Validate end-to-end

```sh
# All three should print "validate-tree: OK":
harness bt validate ~/.learning-harness/learning-harness/root.json
harness bt validate ~/.learning-harness/learning-harness/subtrees/trial-loop.json
harness bt validate ~/.learning-harness/learning-harness/subtrees/pick_and_place_loop.json

# Smoke-test every skill + agent (docstrings, import, --help, narration import, optional redis-serve smoke):
harness test-cycle
harness doctor              # non-zero exit on install problems

# Watch the bus while the loop runs:
redis-cli psubscribe '*'

# Or just see autonomy events:
redis-cli psubscribe 'evt.attempt.*' 'skill.authored*' 'ctl.trial.*'
```

### 5. Stop everything

```sh
harness learn stop
harness claude-shim down
# Kill any spawned ros2 launch / harness-managed subprocesses:
pkill -f "sampling_controller|seg_localize_track_node|bt-runner/skill"
```

## Current known gaps (TODO)

- `high-postmortem` still uses the Anthropic SDK directly (not the shim), so
  it produces no `summary.md`/`proposal.md` unless `ANTHROPIC_API_KEY` is set.
  `high-skill-author` already routes through the shim; the same patch needs
  to land in postmortem.
- `arm_move_to_xyz` (autonomously authored harness wrapper) dispatches via
  `/ik_delta` + `/mars/arm/goto_js_v2`; the actual call path needs validation
  on the live arm. Joint motion has been intermittent during testing.

## Layout

```
.learning-harness/                       # pure infrastructure; no skill/agent code
  CLAUDE.md, README.md, INTERFACING.md, LOOP.md, RECOMMENDATIONS.md
  setup.sh, env.sh, .env*
  pyproject.toml, uv.lock, .python-version  # uv-managed python env for ~/skills + ~/agents

  bin/                                   # CLIs
    harness                              # main entry (thin dispatcher)
    claude-shim, hf_push.py, test-cycle

  shlib/                                 # sourced bash helpers
    common.sh, shell.sh

  cmd/                                   # subcommand dispatchers
    install/{claude,openclaw}.sh
    refs/{refs,mounts,link}.sh
    stack/{up,redis,foxglove,detect,claude_shim}.sh
    learn/                               # 3-tier surface → ~/skills + ~/agents
      learn.sh, reset.sh, observe.sh, plan.sh, exp.sh, episode.sh,
      bt.sh, hf.sh, oe.sh
      skills.sh, aagents.sh              # git management of ~/skills, ~/agents

  pylib/                                 # python package on PYTHONPATH
    harness/{__init__.py, narration.py, validators.py}

  contracts/                             # bus schemas + YAML (data only)
    events.yaml, routes.yaml, channels.yaml,
    bt.schema.json, log_entry.schema.json, …

  oe-skills/                             # harness-authored OpenEvolve programs
    plan/, stuck/

  vendor/                                # vendored upstream clones (read-only)
    openevolve/, act/, behavior-examples/, graspgen/, innate-docs/,
    innate-uninavid/, robohacks-utils/, ros-websocket/

  state/                                 # mutable runtime state
    refs.conf, mounts.conf
    secrets/                             # anthropic.key, hf_token, …
    agents/                              # learn.pid, learn.log, …
    logs/stack/                          # auto-created; stack-component logs

  innate-os -> ~/innate-os               # symlink mount

  runs/                                  # per-trial output dirs (log-stream only)
```

Skills and agents live OUTSIDE this directory:

```
~/skills/<name>/   git repo (own bot's color: marswhite-skills or marsblack-skills)
~/agents/<name>/   git repo (own bot's color)
~/skills.peer/     read-only clone of peer bot's skills
~/agents.peer/     read-only clone of peer bot's agents
```

Bot identity comes from `HARNESS_BOT_COLOR` (default `marswhite`).

## Reference repos (VCS imports)

`harness refs` manages read-only checkouts that agents can consult. They live next to the harness and are force-synced to the tip of their branch by `harness refs sync` (which `setup.sh` calls on every run). Local edits in these dirs will be discarded — treat them as read-only.

Registered in `state/refs.conf`:

| name        | url                                               | branch | path                                       |
| ----------- | ------------------------------------------------- | ------ | ------------------------------------------ |
| innate-docs | https://github.com/innate-inc/innate-docs.git     | main   | `~/.learning-harness/vendor/innate-docs`   |

(other refs follow the same `vendor/<name>` pattern — see `state/refs.conf`)

Commands:

```sh
harness refs list                                # show configured refs + current rev
harness refs sync [name...]                      # fetch + reset --hard origin/<branch>
harness refs add <name> <url> [branch]           # register another repo
harness refs path innate-docs                    # print absolute path (handy in agent prompts)
```

## Local mounts

`harness mounts` is the symlink-only counterpart to `refs` — for working trees that live elsewhere on disk and that the harness must NEVER write to. Currently:

| name      | source            | mount path                            |
| --------- | ----------------- | ------------------------------------- |
| innate-os | `~/innate-os`     | `~/.learning-harness/innate-os`       |

```sh
harness mounts list                              # status
harness mounts link                              # (re)create symlinks
harness mounts add <name> <abs-source> [path]    # register another
harness mounts path innate-os                    # print absolute mount path
```

## Cron / auto-sync

To keep refs fresh automatically, add a cron entry or systemd timer (not installed by default):

```cron
0 * * * *  /home/$USER/.learning-harness/bin/harness refs sync >/dev/null 2>&1
```

## Common commands

```sh
harness status              # what's installed, versions, link state
harness setup               # full bootstrap (idempotent)
harness install <tool>      # install one tool: claude | openclaw
harness link [--dry-run]    # (re)link shared assets
harness shell               # add source line to ~/.zshrc and ~/.bashrc
harness doctor              # sanity checks; non-zero exit on problems
```

## Overriding installers

Each installer respects env vars so you can point at a private mirror or pinned version:

| Tool     | Env var                          | Default                                                |
| -------- | -------------------------------- | ------------------------------------------------------ |
| claude   | `HARNESS_CLAUDE_INSTALL_CMD`     | `npm install -g @anthropic-ai/claude-code`             |
| openclaw | `HARNESS_OPENCLAW_INSTALL_CMD`   | `npm install -g openclaw`                              |

You can also set `HARNESS_NPM_PREFIX` to install into a vendored prefix (e.g. `~/.openclaw/tools/node-v22.22.0`).

## Portability

No hard-coded `/home/jetson1` paths — everything uses `$HOME`. The Jetson is just the first machine this runs on.
