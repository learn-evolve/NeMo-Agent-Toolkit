# `harness oe stuck` — when we're stuck on a bug

Run this when the robot has been failing the same task for a while and
the local agents (`high-postmortem`, `mid-corrector`) aren't getting us
out. It gathers what we've already tried, then evolves a debug plan
for N cycles — including branches for shipping sensor logs to the cloud
and for web-searching the exact error.

## TL;DR

```sh
harness oe stuck --cycles 10 \
  --note "navigation skill keeps timing out on the doorway frame"
```

After ~20 minutes (each cycle is ~90–130 s of Claude time) the plan
lands at:

```
~/.learning-harness/runs/oe/stuck/<timestamp>/best/best_program.md
```

Open it, read sections 1–7, and follow §3 ("Concrete next steps") in
order. If nothing in §3 worked, §7 ("Escalation") tells you what to do
next.

## What it does, step by step

1. **Gathers context** (`cmd/learn/oe_gather_context.py`)
   - Scans `runs/` for every `trial.json`, sorts by close-time, picks
     the 5 most recent failures.
   - Copies each failure's `trial.json` + tails (100 lines) of
     `log.jsonl`, `narration.jsonl`, `actions.jsonl`, `llm_traces.jsonl`
     into `oe-skills/stuck/context/trials/<trial_id>/`.
   - Summarizes failures into `context/recent_failures.md`.
   - Pulls `summary.md` / `proposal.md` / `proposal.diff` from prior
     trials (what `high-postmortem` already proposed) into
     `context/already_tried.md`.
   - Tails 200 lines of narration into `context/narration_tail.txt`.
   - Writes `context/manifest.json` (index + stats).
   - Drops the operator note into `context/note.txt`.

2. **Starts the Claude shim** if it's not already up
   (`harness claude-shim up`). The shim is at
   `http://127.0.0.1:11435/v1` and fronts the locally-installed
   `claude` CLI, so no API key is needed.

3. **Runs OpenEvolve** for `--cycles N` (default 10) against
   `oe-skills/stuck/initial_program.md`. Each cycle, Claude:
   - reads the context bundle (Read tool),
   - optionally WebSearches the exact error string and WebFetches the
     top GitHub issue or ROS Answers thread,
   - rewrites the document to replace `_TBD_` placeholders with
     specifics,
   - avoids re-proposing anything from `already_tried.md` (the
     evaluator's `novelty` dimension penalizes overlap).

4. **Writes the best document** to
   `runs/oe/stuck/<timestamp>/best/best_program.md` and prints a metric
   summary.

## Output document — the seven sections

| §  | Section                       | What goes there                                            |
| -- | ----------------------------- | ---------------------------------------------------------- |
| 1  | Root-cause hypothesis         | Most likely cause + 2–3 ranked alternatives                |
| 2  | Why prior attempts failed     | For each attempt in `already_tried.md`, the bad assumption |
| 3  | Concrete next steps           | ≥3 actions not in `already_tried.md`, each reproducible    |
| 4  | Cloud log shipping            | `ros2 bag` + `harness hf trial` + cloud-side analysis      |
| 5  | Web-search & web-fetch debug  | Cited URLs (GitHub issues, ROS Answers, upstream docs)     |
| 6  | Verification                  | Exact metric / channel / file that flips on a fix          |
| 7  | Escalation                    | What to do if §3 doesn't resolve it                        |

## Flags

| Flag             | Default | Effect                                                |
| ---------------- | ------- | ----------------------------------------------------- |
| `--cycles N`     | `10`    | OpenEvolve iterations to run                          |
| `--note "…"`     | empty   | Free-text describing what we're stuck on              |
| `--dry-run`      | off     | Gather context and exit; skip the run                 |
| `--no-shim`      | off     | Skip the auto-start of `harness claude-shim`          |

## Rubric (how the evaluator scores each candidate)

`oe-skills/stuck/evaluator.py` returns 7 metrics, `combined_score` =
mean:

| Dimension      | Reward                                                              |
| -------------- | ------------------------------------------------------------------- |
| `sections`     | Required headings present (Root-cause … Escalation)                 |
| `anchors`      | Real on-disk path refs (`~/.learning-harness/`, `~/skills/`, …)     |
| `concrete_cli` | Concrete commands (`harness …`, `ros2 …`, `redis-cli`, …)           |
| `cloud_logs`   | Mentions `ros2 bag` + `episode.h5` + HuggingFace push               |
| `web_debug`    | Mentions WebSearch / WebFetch / cites at least one URL              |
| `tbd_filled`   | `_TBD_` placeholders removed                                        |
| `novelty`      | Does **not** re-suggest anything from `already_tried.md`            |

Baseline (seed, before any iteration): ~0.857. After 1 cycle: ~0.93.
With 10 cycles you typically land 0.95+.

## Cost & duration

- Each cycle is one `POST /v1/chat/completions` to the shim, which
  spawns `claude -p` once. Cost ≈ \$0.20–\$0.60 per cycle on
  `claude-sonnet-4-6` (the shim's `--budget-usd 5.0` cap is a hard
  ceiling).
- Wall-clock: ~90–130 s per cycle. Ten cycles ≈ 20 minutes.
- Early stopping kicks in if `combined_score` doesn't improve by more
  than `0.01` for 4 cycles (configured in `oe-skills/stuck/config.yaml`).

## When to invoke

Right now: **manually**. Symptoms that say it's time:

- Same `spec.skill` has failed ≥5 times in the last hour.
- `high-postmortem` proposals are getting rejected by `low-executor`.
- `mid-corrector` is firing `ctl.plan.amend` but the trial outcome
  doesn't change.
- You're about to write a debug plan by hand and you don't yet know
  what's wrong.

Auto-trigger (planned, not wired): a counter in
`~/skills/low-executor/skill.py` that bumps on `evt.attempt.failure`
keyed by `spec.skill` and spawns `harness oe stuck --cycles 10` when
the counter hits 5 for the same skill.

## Example session

```sh
# you suspect the doorway navigation is wedged
$ harness oe stuck --cycles 10 \
    --note "navigation skill keeps timing out on the doorway frame"

[*] oe stuck: gathering context -> .../oe-skills/stuck/context
gathered: 14 trials scanned, 5 failures bundled, 3 proposals included
[✓] context bundled:
  …/context/manifest.json (334 bytes)
  …/context/recent_failures.md (4.2 KB)
  …/context/already_tried.md (6.1 KB)
  …/context/narration_tail.txt (12 KB)
  …/context/trials/exp-final-t14/ (4 files)
  …
[*] ensuring claude-shim is up
[✓] claude-shim: up (pid=…) on http://127.0.0.1:11435
[*] oe run: project=stuck initial=initial_program.md -> runs/oe/stuck/20260518-160545

Iteration 1: combined_score=0.857 → 0.929 (+0.072)
Iteration 2: combined_score=0.929 → 0.943 (+0.014)
…
Iteration 10: combined_score=0.957 → 0.957 (early stop)

Evolution complete!  Best at runs/oe/stuck/20260518-160545/best/best_program.md
```

Then:

```sh
# read the plan
$ less ~/.learning-harness/runs/oe/stuck/20260518-160545/best/best_program.md

# follow §3 step 1 …
```

## Files this command touches

| Path                                              | Read / Write |
| ------------------------------------------------- | ------------ |
| `runs/**/trial.json` and sidecars                 | read         |
| `state/logs/**/narration.jsonl`                   | read         |
| `oe-skills/stuck/context/`                        | write (clears + rewrites every run) |
| `oe-skills/stuck/initial_program.md`              | read (seed; never written) |
| `runs/oe/stuck/<ts>/`                             | write (output) |
| `state/logs/stack/claude-shim.log`                | append (shim) |

## See also

- [`oe.md`](oe.md) — general `harness oe` wrapper (list / run / path)
- [`claude-shim.md`](claude-shim.md) — the HTTP shim that fronts Claude CLI
- `cmd/learn/oe_gather_context.py` — the context-gather script (≈170 LOC)
- `oe-skills/stuck/README.md` — project-local README
- `vendor/openevolve/README.md` — upstream OpenEvolve docs
