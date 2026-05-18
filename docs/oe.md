# `harness oe` — OpenEvolve wrapper

Thin wrapper around the vendored OpenEvolve runner at
`vendor/openevolve/openevolve-run.py`. The harness ships two projects
in `oe-skills/`:

| Project | Purpose                                                              | Doc                                |
| ------- | -------------------------------------------------------------------- | ---------------------------------- |
| `plan`  | Evolves the behavior-tree orchestration plan at `runs/plans/bt-orchestration-plan.md` | (none — see project's README) |
| `stuck` | "We're stuck on a bug" debug-plan evolver                            | [oe-stuck.md](oe-stuck.md)         |

## Subcommands

```text
harness oe list                          list projects under oe-skills/
harness oe run <project> [args...]       run a project end-to-end
harness oe stuck [--cycles N] [--note]   special-case: stuck-bug workflow
harness oe path <project>                print absolute path of a project
harness oe help                          this help text
```

## Project layout

Each project under `oe-skills/<name>/` must contain:

| File                  | Purpose                                                |
| --------------------- | ------------------------------------------------------ |
| `initial_program.md`  | Seed program (markdown is fine; .py also supported)    |
| `evaluator.py`        | `evaluate(path) -> dict[str, float]` with `combined_score` |
| `config.yaml`         | OpenEvolve config; `llm.api_base` should point at the Claude shim |
| `README.md`           | Project-local notes                                    |

`harness oe run <name>` auto-starts the Claude shim (`harness claude-shim up`)
unless `--no-shim` is passed. Outputs land at
`runs/oe/<project>/<timestamp>/`.

## Adding a new project

```sh
mkdir -p ~/.learning-harness/oe-skills/myproj
# write initial_program.md, evaluator.py, config.yaml
~/.learning-harness/bin/harness oe run myproj --iterations 5
```

Copy from `oe-skills/plan/` or `oe-skills/stuck/` as a starting point.
Common gotchas:

- The evaluator's `combined_score` is what OpenEvolve maximizes;
  make sure it's a *float in [0, 1]*, otherwise comparisons across
  islands get weird.
- The config's `llm.api_base` should be the shim:
  `http://127.0.0.1:11435/v1`. The shim ignores `api_key` so set it to
  any non-empty placeholder.
- Cascade evaluation needs an `evaluate_stage1` function — leave
  `cascade_thresholds: []` in the config if you don't have one.

## Cost & duration

Each OpenEvolve iteration = one Claude API call via the shim
(`claude-sonnet-4-6` by default) ≈ \$0.20–\$0.60 and ~90–130 s.
The shim's `--budget-usd 5.0` is a hard ceiling per call.

To run cheaper experiments, switch to Haiku in the project's
`config.yaml`:

```yaml
llm:
  models:
    - name: "claude-haiku-4-5"
      weight: 1.0
```

## See also

- [`oe-stuck.md`](oe-stuck.md) — the `stuck` project specifically
- [`claude-shim.md`](claude-shim.md) — the HTTP shim
- `cmd/learn/oe.sh` — dispatcher (≈140 LOC)
- `vendor/openevolve/README.md` — upstream OpenEvolve docs
