# docs — learning-harness operator notes

Short, copy-pasteable operator docs for the harness commands that aren't
covered by `harness <cmd> --help`. The CLI help stays terse; these pages
add *why*, *when*, and *what to look at after it runs*.

## Pages

| Page                            | Topic                                                              |
| ------------------------------- | ------------------------------------------------------------------ |
| [oe-stuck.md](oe-stuck.md)      | `harness oe stuck` — debug-plan evolver for repeated failures      |
| [oe.md](oe.md)                  | `harness oe` — general OpenEvolve wrapper (list / run / path)      |
| [claude-shim.md](claude-shim.md)| `harness claude-shim` — OpenAI-compatible front for the Claude CLI |

For the directory layout, see the top-level [`CLAUDE.md`](../CLAUDE.md);
for the bus contract surface, see [`INTERFACING.md`](../INTERFACING.md).

## Conventions

- All paths in these docs are absolute from `~/.learning-harness/` unless
  prefixed with `~/skills` or `~/agents` (which live outside the harness).
- Commands assume `env.sh` has been sourced so `harness` is on `$PATH`.
- "Trial dir" means `~/.learning-harness/runs/<exp_id>/trials/<trial_id>/`
  with the canonical 9-file layout (`trial.json` + 8 JSONL sidecars +
  `episode.h5`). Only the `log-stream` skill writes there.
