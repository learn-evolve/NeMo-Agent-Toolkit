# learning-harness

Reproducible bootstrap for the three CLI tools used on this account:

- **claude** — `~/.claude` — Anthropic's Claude Code CLI
- **openclaw** — `~/.openclaw` — Openclaw agent runtime (gateway, plugins, discord bridge)

## Quick start

```sh
~/.learning-harness/setup.sh
```

Re-running is safe; every step is idempotent. The script will:

1. **Detect** which tools are already installed and report versions.
2. **Install** anything missing (skips tools that exist).
3. **Link** `~/skills` and `~/agents` into each tool's expected path.
4. **Wire shell** by appending one `source` line to `~/.zshrc` / `~/.bashrc`.

## Layout

```
.learning-harness/                       # pure infrastructure; no skill/agent code
  CLAUDE.md, README.md, INTERFACING.md, LOOP.md, RECOMMENDATIONS.md
  setup.sh, env.sh, .env*
  requirements.txt                       # python deps for ~/skills + ~/agents

  bin/                                   # CLIs
    harness                              # main entry (thin dispatcher)
    claude-shim, hf_push.py, test-cycle

  shlib/                                 # sourced bash helpers
    common.sh, shell.sh

  cmd/                                   # subcommand dispatchers
    install/{claude,openclaw}.sh
    refs/{refs,mounts,link}.sh
    stack/{up,redis,ollama,foxglove,detect,claude_shim}.sh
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
