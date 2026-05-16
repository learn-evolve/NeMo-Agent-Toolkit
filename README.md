# learning-harness

Reproducible bootstrap for the three CLI tools used on this account:

- **claude** — `~/.claude` — Anthropic's Claude Code CLI
- **codex** — `~/.codex` — OpenAI Codex CLI
- **openclaw** — `~/.openclaw` — Openclaw agent runtime (gateway, plugins, discord bridge)

## Quick start

```sh
~/.learning-harness/setup.sh
```

Re-running is safe; every step is idempotent. The script will:

1. **Detect** which tools are already installed and report versions.
2. **Install** anything missing (skips tools that exist).
3. **Link** shared `share/{skills,memories,agents}` into each tool's expected path.
4. **Wire shell** by appending one `source` line to `~/.zshrc` / `~/.bashrc`.

## Layout

```
.learning-harness/
  setup.sh          # one-shot bootstrap
  env.sh            # sourced by ~/.zshrc to put bin/ on PATH
  bin/harness       # dispatcher: status | setup | install | link | shell | doctor
  lib/              # implementation, one file per concern
  share/            # source of truth for cross-tool assets
    skills/         # symlinked into ~/.claude/skills and ~/.openclaw/plugin-skills/shared
                    # (codex is left alone; it has built-in skills under .system/ — hand-link if needed)
    agents/         # symlinked into ~/.openclaw/agents/shared
  installs/         # skill-pack recipes (markdown + paste-ready Claude prompts) —
                    # not auto-executed; read, then run the prompt
  state/
    refs.conf       # VCS reference repos    (name|url|branch|path) — git-managed
    mounts.conf     # local symlink mounts   (name|src|path)        — never written
  innate-docs/      # VCS reference (managed) — kept at origin/main by `harness refs sync`
  innate-os         # symlink mount -> ~/innate-os (your live working tree)
```

## Reference repos (VCS imports)

`harness refs` manages read-only checkouts that agents can consult. They live next to the harness and are force-synced to the tip of their branch by `harness refs sync` (which `setup.sh` calls on every run). Local edits in these dirs will be discarded — treat them as read-only.

Registered in `state/refs.conf`:

| name        | url                                               | branch | path                             |
| ----------- | ------------------------------------------------- | ------ | -------------------------------- |
| innate-docs | https://github.com/innate-inc/innate-docs.git     | main   | `~/.learning-harness/innate-docs` |

Commands:

```sh
harness refs list                                # show configured refs + current rev
harness refs sync [name...]                      # fetch + reset --hard origin/<branch>
harness refs add <name> <url> [branch]           # register another repo
harness refs path innate-docs                    # print absolute path (handy in agent prompts)
```

## Local mounts

`harness mounts` is the symlink-only counterpart to `refs` — for working trees that live elsewhere on disk and that the harness must NEVER write to. Currently:

| name      | source            | mount path                          |
| --------- | ----------------- | ----------------------------------- |
| innate-os | `~/innate-os`     | `~/.learning-harness/innate-os`     |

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
harness install <tool>      # install one tool: claude | codex | openclaw
harness link [--dry-run]    # (re)link shared assets
harness shell               # add source line to ~/.zshrc and ~/.bashrc
harness doctor              # sanity checks; non-zero exit on problems
```

## Overriding installers

Each installer respects env vars so you can point at a private mirror or pinned version:

| Tool     | Env var                          | Default                                                |
| -------- | -------------------------------- | ------------------------------------------------------ |
| claude   | `HARNESS_CLAUDE_INSTALL_CMD`     | `npm install -g @anthropic-ai/claude-code`             |
| codex    | `HARNESS_CODEX_INSTALL_CMD`      | `npm install -g @openai/codex`                         |
| openclaw | `HARNESS_OPENCLAW_INSTALL_CMD`   | `npm install -g openclaw`                              |

You can also set `HARNESS_NPM_PREFIX` to install into a vendored prefix (e.g. `~/.openclaw/tools/node-v22.22.0`).

## Portability

No hard-coded `/home/jetson1` paths — everything uses `$HOME`. The Jetson is just the first machine this runs on.
