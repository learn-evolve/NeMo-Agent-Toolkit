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

2. **Do NOT add harness skill or agent code under `~/innate-os/`.** Innate-os is
   the robot OS. Its `skills/` and `agents/` directories hold working robot
   primitives (`arm_move_to_xyz.py`, `chess_agent.py`, …), and the harness may
   call those primitives directly while running trials. Keep new harness skills
   in `~/skills`, but small targeted rewrites to `~/innate-os/skills` are
   allowed when a primitive is stuck or needs a local fix.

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

7. **Haiku/low-cost stuck recovery may make small code rewrites.** When a
   stuck task has enough evidence of a local bug, the Haiku path or another
   low-cost rewrite loop may propose or apply narrow, testable edits to
   `~/skills/<name>/` or to the called primitive under `~/innate-os/skills`.
   Keep those edits tied to the observed failure.

## Per-skill eval framework

1. **Every new skill MUST ship `eval/scenarios.yaml` + `eval/expected.yaml`.**
   `high-skill-author` enforces this — a skill landed without an eval starter
   fails the inventory gate and will be rejected by `harness doctor`.

2. **`~/skills/_skill_eval` is the canonical evaluator.** Per-skill `eval.py`
   overrides are RARE. Do not write one unless the scenario truly cannot be
   expressed as a `scenarios.yaml` + `expected.yaml` pair (e.g. it needs
   hardware-conditional branching or custom frame scoring). See
   `docs/RECOMMENDATIONS.md` for the decision rule.

3. **Every eval run appends one record to `~/skills/<name>/lessons.jsonl`** —
   pass/fail, scenario id, and the diff between expected and observed bus
   trace. The mid-corrector reads `lessons.jsonl` on each tick.

4. **If `HARNESS_HF_OFF=0`, the run also pushes to HuggingFace** with a
   manifest keyed by ISO datetime (see
   `contracts/hf_eval_manifest.schema.json`). Set `HARNESS_HF_OFF=1` to skip
   the push (default off-device; on by default on the Jetson).

See `README.md` for the layout overview, `docs/INTERFACING.md` for the
bus/contract surface, `docs/LOOP.md` for how the eval cycle fits the larger
loop, and `docs/RECOMMENDATIONS.md` for design notes.
