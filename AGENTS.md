# AGENTS.md — learning-harness

This directory is **pure infrastructure**. It contains bootstrap scripts, env
plumbing, bus contracts, vendored upstream code, and per-trial run dirs. It
ships **no skill or agent content of its own**.

Layout (see `README.md` for details):

| Path        | Purpose                                                      |
| ----------- | ------------------------------------------------------------ |
| `bin/`      | CLIs (`harness`, `llm-shim`, `hf_push.py`, `test-cycle`)  |
| `shlib/`    | sourced bash helpers (`common.sh`, `shell.sh`)               |
| `cmd/`      | subcommand dispatchers (`install/`, `learn/`, `refs/`, `stack/`) |
| `pylib/`    | python package on PYTHONPATH — `harness.{narration,validators,…}` |
| `contracts/`| bus schemas + YAML (events, routes, channels, *.schema.json) |
| `oe/`| harness-authored OpenEvolve programs (`plan/`, `stuck/`)     |
| `vendor/`   | vendored upstream clones (openevolve, act, graspgen, …)      |
| `state/`    | mutable runtime state (logs, snapshots, secrets, pids)       |
| `runs/`     | per-trial output dirs (owned by `log-stream` skill)          |

Skills and agents live OUTSIDE this tree:

| Kind   | Path                          | Git repo                          |
| ------ | ----------------------------- | --------------------------------- |
| Skills | `~/skills/<name>/`            | `${HARNESS_BOT_COLOR}-skills`     |
| Agents | `~/agents/<name>/`            | `${HARNESS_BOT_COLOR}-agents`     |

The harness exposes them to the installed CLIs by symlink:

```
~/.codex/skills/shared  -> ~/skills          # via cmd/refs/link.sh
~/.codex/agents         -> ~/agents          # via cmd/refs/link.sh
~/.openclaw/plugin-skills/shared -> ~/skills
~/.openclaw/agents/shared        -> ~/agents
```

`~/innate-os` is the application that **calls** those skills and agents. The
harness references it directly through `INNATE_OS_ROOT` / `INNATE_OS_DIR`
env vars (see `docs/getting-started.md`). Do NOT mount it inside this tree;
there must be no `~/.learning-harness/innate-os` symlink or directory.

## Rules for working in this repo

1. **Do NOT add skill or agent code under `.learning-harness/`.** New skills go
   under `~/skills/<name>/`; new agents go under `~/agents/<name>/`. The
   harness only contains the scripts that find, link, and orchestrate them.

2. **Do NOT add skill or agent code under `~/innate-os/`.** Innate-os is the
   robot OS — it imports and invokes skills/agents but does not own them. Its
   `skills/` and `agents/` directories hold legacy robot primitives
   (`arm_move_to_xyz.py`, `chess_agent.py`, …); treat those as frozen unless
   the user asks otherwise.

3. **Scaffold with the harness CLI** so the layout is consistent:
   ```sh
   harness skills new <name>          # creates ~/skills/<name>/{SKILL.md,skill.py,success/,failure/}
   harness agents-share new <name>    # creates ~/agents/<name>/{AGENT.md,agent.py,prompts/,tools/,success/,failure/}
   ```

4. **`cmd/` scripts are thin dispatchers.** Keep heavy logic out of bash; put
   it in the skill/agent it dispatches to. Each `cmd/` script should be
   readable in one screen.

5. **State that survives across runs** lives in `state/` (PIDs, logs,
   snapshots, secrets). State that belongs to one trial lives in `runs/<id>/`
   and is owned by the `log-stream` skill — nothing else writes there.

6. **Refs and mounts are read-only.** `vendor/` is force-synced from upstream
   by `harness refs sync`; `~/innate-os` is referenced via env vars, not
   mounted into this tree. Local edits to either will be lost or will leak
   into the wrong repo.

See `README.md` for the layout overview, `docs/INTERFACING.md` for the
bus/contract surface, and `docs/RECOMMENDATIONS.md` for design notes.
