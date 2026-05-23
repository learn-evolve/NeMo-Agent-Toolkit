# learning-harness

The robot's brain stem. A small, opinionated bootstrap that wires up
two CLIs (`codex`, `openclaw`), a Redis bus, a behavior-tree engine,
and a 3-tier LLM-backed learner on top of `~/skills` and `~/agents`.

**This repo holds infrastructure, not policy.** Skills (the doers) live
in `~/skills`. Agents (the thinkers) live in `~/agents`. This tree
contains only the wiring that finds, links, schedules, and observes
them.

---

## Quick start

```sh
pip install --user uv                  # one-time
~/.learning-harness/setup.sh           # idempotent bootstrap

# Daily
harness up                             # safe stack: bus + listeners + agents (no motion)
harness up --with-motion               # adds maurice_bringup + planners + behavior-tree-runner
harness start                          # launch the root BT (trees/root.json)
harness eval e2e smoke                 # sequenced bus-message + screenshot eval → VLM-readable report
harness doctor                         # green = nothing is STUB and inventory has no drift
harness down                           # stop everything
```

### Enable on reboot (systemd)

```sh
sudo cp ~/.learning-harness/systemd/learning-harness.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable learning-harness.service
```

After reboot the harness comes up to "online + waiting" (bus up, every CONTINUOUS_SERVICES daemon alive, BT runner idle on the first verbal task). Motion is OFF by default — set `Environment=HARNESS_BOOT_AUTOSTART_MOTION=1` in the unit file to opt in, only after the operator has confirmed e-stop reset. Logs: `journalctl -u learning-harness.service -f` and `/var/log/learning-harness-bringup.log`.

---

## Three tiers in one breath

```
LOW   skills daemons + one-shot BT leaves   (~/skills/*)
MID   long-running corrector + tester       (~/agents/{mid-corrector,mid-skill-tester})
HIGH  on-demand planner / postmortem /      (~/agents/high-*)
      skill-author — spawned by low-ingest
      from contracts/routes.yaml triggers
```

LOW does, MID watches and proposes corrections, HIGH reasons over
whole-trial outcomes and authors new skills or BT subtrees. All three
talk over the Redis bus. The full event taxonomy is in
[`contracts/events.yaml`](contracts/events.yaml); the routing table is
[`contracts/routes.yaml`](contracts/routes.yaml).

---

## Continual learning — the per-skill loop

Every skill carries its own evaluation runs: `eval/scenarios.yaml` +
`eval/expected.yaml` describe inputs and expected bus traces, the base
`_skill_eval` skill drives them, and each run writes `report.md` plus
frames into `runs/_skill_eval/<skill>/<ts>/`. Reports feed back into
Codex/Claude via `harness ingest`, which bundles the report + recent
lessons + skill source into one LLM-readable blob. Lessons accumulate
per-skill in `~/skills/<name>/lessons.jsonl` across trials, so neither
the mid-corrector nor the next eval run starts cold.

```
trial ─► high-postmortem ─► lessons.jsonl ─► mid-corrector tick reads back
                                  ▲
                                  │
skill-eval ─► report.md ─► harness ingest ─► Codex/Claude ─► suggested patch
```

Three commands worth memorizing:

```sh
harness skill-eval run <skill>        # one skill, one scenario set
harness skill-eval all                # every skill with an eval/ dir
harness ingest bundle <skill>         # LLM-ready bundle (report + lessons + source)
```

---

## File tree — every file, justified

> Generated 2026-05-23. `vendor/`, `.venv/`, `.git/` and runtime
> outputs (`runs/_eval/<ts>/`) are omitted from per-file commentary.
> Run `harness doctor` to confirm this tree still matches reality.

```
.learning-harness/
├── README.md                        ← this file: user-facing entry point
├── AGENTS.md                        ← rules for agents working IN this repo (don't add skill/agent code here)
├── LICENSE                          ← MIT
├── setup.sh                         ← one-shot bootstrap (uv sync, refs link, shell wire) — idempotent
├── env.sh                           ← sourced from ~/.zshrc/~/.bashrc; exports HARNESS_ROOT + PATH + PYTHONPATH
├── pyproject.toml                   ← uv-managed Python deps; pinned across ~/skills + ~/agents
├── uv.lock                          ← locked dep tree
├── .python-version                  ← pins 3.10 to match Jetson's /usr/bin/python3.10
├── .env / .env.example              ← runtime env (secrets, endpoints); .env is gitignored
├── .gitignore, .editorconfig        ← repo hygiene
│
├── bin/                             ← user-facing CLIs (on PATH via env.sh)
│   ├── harness                      ← main dispatcher; every `harness <subcmd>` routes through here
│   ├── harness-eval                 ← Python driver for `harness eval e2e`; emits sequenced bus messages + screenshots + VLM report
│   ├── llm-shim                     ← local model-backed OpenAI/Anthropic-compatible HTTP shim (no provider keys needed on-device)
│   ├── codex-shim                   ← compatibility alias for llm-shim
│   ├── test-cycle                   ← smoke-test every skill + agent (docstring markers, import, --help, optional redis-serve)
│   ├── harness-skill-eval           ← driver for `harness skill-eval`; runs per-skill eval/ scenarios → report.md + frames
│   ├── harness-ingest               ← driver for `harness ingest`; bundles report + lessons + skill source for Codex/Claude
│   └── hf_push.py                   ← push a finalized trial dir to HuggingFace; called by episode-close
│
├── cmd/                             ← bash subcommand dispatchers (thin shims; logic lives in skills/agents/pylib)
│   ├── install/
│   │   ├── codex.sh                 ← `harness install codex`
│   │   └── openclaw.sh              ← `harness install openclaw`
│   │
│   ├── learn/                       ← 3-tier surface — operates on ~/skills + ~/agents
│   │   ├── learn.sh                 ← `harness learn start|stop|status|replan` — owns low-ingest pid + log
│   │   ├── bt.sh                    ← `harness bt validate|run|apply-patch|respond` — BT engine façade
│   │   ├── episode.sh               ← `harness episode close <trial-dir>` — finalize + HF push
│   │   ├── eval.sh                  ← `harness eval e2e|report|list` — VLM-readable end-to-end eval
│   │   ├── skill_eval.sh            ← `harness skill-eval run|all|list` — per-skill eval driver (delegates to _skill_eval)
│   │   ├── ingest.sh                ← `harness ingest bundle|list` — LLM-ingestion bundler for Codex/Claude
│   │   ├── evaluate.sh              ← `harness evaluate capture|finalize` — stage evaluator
│   │   ├── exp.sh                   ← `harness exp plan|run|consolidate|eval` — experiment lifecycle
│   │   ├── hf.sh                    ← `harness hf trial|skill|experiment|messages` — unified HF push
│   │   ├── observe.sh               ← `harness observe` — one-shot obs_bridge state read
│   │   ├── plan.sh                  ← `harness plan online|offline`
│   │   ├── reset.sh                 ← `harness reset` — bot reset + state snapshot
│   │   ├── oe.sh                    ← `harness oe list|run|stuck|path` — OpenEvolve runner
│   │   ├── oe_gather_context.py     ← helper for oe.sh; gathers trial context for OE runs
│   │   ├── skills.sh                ← `harness skills list|new|publish|pull|status` — git mgmt of ~/skills
│   │   └── aagents.sh               ← `harness agents-share list|new|publish|pull|status` — git mgmt of ~/agents
│   │
│   ├── refs/
│   │   ├── refs.sh                  ← `harness refs list|sync|add|path` — read-only VCS imports (shallow clones, depth=1)
│   │   ├── mounts.sh                ← `harness mounts list|link|add|path` — local symlink mounts
│   │   └── link.sh                  ← `harness link` — relink ~/skills + ~/agents into ~/.codex + ~/.openclaw
│   │
│   └── stack/
│       ├── up.sh                    ← `harness up|down|status|restart|logs|agents` — main stack launcher; defines CONTINUOUS_SERVICES
│       ├── redis.sh                 ← `harness redis up|down|status|ping|shell|logs|url`
│       ├── foxglove.sh              ← `harness foxglove up|down|status|logs|url`
│       ├── llm_shim.sh              ← `harness llm-shim up|down|status|ping|logs|url`
│       ├── codex_shim.sh            ← compatibility alias for llm_shim.sh
│       ├── codex_agent.sh           ← tmux session integration for the Codex CLI agent
│       ├── detect.sh                ← `harness status detect` — install/version detection table
│       └── inventory.sh             ← `harness inventory [--json]` — canonical skill/agent inventory from frontmatter
│
├── shlib/                           ← sourced bash helpers (NOT executables)
│   ├── common.sh                    ← info/warn/err/ok print helpers + state-path resolution; sourced everywhere
│   └── shell.sh                     ← `harness shell` — append env.sh source line to ~/.zshrc + ~/.bashrc
│
├── pylib/harness/                   ← Python package on PYTHONPATH (importable as `harness.*`)
│   ├── __init__.py                  ← re-exports Narration + validators
│   ├── narration.py                 ← bus-narrated logger; 48 callers across skills+agents (most-used module)
│   ├── validators.py                ← runtime schema/contract validators (required_fields, matches_event_schema)
│   ├── bt_compile.py                ← compile JSON BT → py_trees 2.x graph; used by ~/skills/behavior-tree-runner
│   ├── bus_log.py                   ← Redis-bus structured logging helpers
│   ├── inventory.py                 ← backend for `harness inventory`; parses SKILL.md/AGENT.md frontmatter
│   ├── doctor_checks.py             ← backend for `harness doctor`; STUB-detection, missing-SUCCESS.md, inventory drift
│   ├── lessons.py                   ← cross-trial memory ledger: append / recent / recurring_failure_mode (per skill)
│   ├── skill_eval.py                ← backend for `harness skill-eval`; loads eval/scenarios.yaml, runs base evaluator, writes report.md
│   ├── ingest.py                    ← backend for `harness ingest`; assembles report + lessons + skill source into one LLM-ready bundle
│   ├── hf_eval_push.py              ← push runs/_skill_eval/<skill>/<ts>/ to HF (manifest keyed by ISO datetime)
│   ├── stage_evaluator.py           ← backend for `harness evaluate`; per-stage trial scoring
│   ├── trial_index.py               ← index of finalized trials consumed by HF push
│   └── verify.py                    ← post-trial verification utilities
│
├── contracts/                       ← bus schemas + YAML (data only; no executable code)
│   ├── bt.schema.json               ← canonical Behavior-Tree JSON schema (Draft 2020-12)
│   ├── routes.yaml                  ← channel-glob → target routing table; consumed by low-ingest
│   ├── channels.yaml                ← canonical bus channels with descriptions
│   ├── events.yaml                  ← event taxonomy (evt.* names + payload shapes)
│   ├── interrupt_levels.yaml        ← interrupt-level table (operator / safety / hardware)
│   ├── policy.defaults.yaml         ← default policy values (timeouts, retry counts)
│   ├── episode_message.schema.json  ← schema for episode-close output records
│   ├── log_entry.schema.json        ← schema for runs/<trial>/log.jsonl entries
│   ├── plan_request.schema.json     ← schema for planner input
│   ├── plan_response.schema.json    ← schema for planner output
│   ├── skill_version.schema.json    ← schema for ~/skills/<name>/versions/v<NNN>/manifest
│   ├── hf_eval_manifest.schema.json ← schema for HF eval-push manifests (ISO datetime key + skill + scores)
│   └── eval-scenarios/
│       └── smoke.yaml               ← reference scenario consumed by `harness eval e2e smoke`
│
├── trees/                           ← behavior-tree definitions (JSON, schema-validated, py_trees-compiled)
│   ├── root.json                    ← top-level orchestrator: boot → first-task → trial-loop ‖ janitor ‖ harvest
│   ├── smoke-root.json              ← short tree for `harness start --smoke`
│   ├── subtrees/
│   │   ├── trial-loop.json          ← canonical per-trial subtree (event-driven; non-blocking)
│   │   ├── per_attempt_v2.json      ← inner attempt loop delegated by trial-loop
│   │   ├── observe-once.json        ← ground-state capture (single observe call)
│   │   ├── janitor.json             ← parallel housekeeping (rotates logs, prunes old runs)
│   │   └── harvest.json             ← parallel batch dispatch for finalized trials
│   └── proposed/
│       └── README.md                ← inbox for high-skill-author + bt-author authored subtrees; human-promoted to subtrees/
│
├── oe/                              ← OpenEvolve programs the harness runs via `harness oe`
│   ├── plan/                        ← plan synthesizer evolution program
│   ├── stuck/                       ← stuck-recovery evolution program
│   ├── task_plan_synth/             ← OE substrate for the plan_synth skill
│   └── task_prompt_refine/          ← OE substrate for the prompt_refine skill
│                                       (each dir: config.yaml, evaluator.py, initial_program.md, README.md)
│
├── docs/                            ← Markdown documentation (no code deps)
│   ├── README.md                    ← docs index
│   ├── architecture.md              ← system architecture deep-dive
│   ├── bt-authoring.md              ← how to author BTs (schema + examples)
│   ├── data-pipeline.md             ← trial → episode-close → HF flow
│   ├── getting-started.md           ← first-time-user walkthrough
│   ├── system-design-mermaid.md     ← Mermaid diagrams of the 3-tier flow
│   ├── troubleshooting.md           ← common failure modes + fixes
│   ├── INTERFACING.md               ← bus contracts + schema reference for skill authors
│   ├── LOOP.md                      ← the autonomous-learning loop, end-to-end
│   └── RECOMMENDATIONS.md           ← design recommendations / known trade-offs
│
├── tests/                           ← pytest suite
│   ├── test_bt_assets.py            ← root + subtree JSONs parse and schema-validate
│   ├── test_bt_compile_units.py     ← bt_compile unit tests
│   ├── test_bus_log.py              ← bus_log helpers
│   ├── test_inventory_helpers.py    ← inventory.py helpers
│   ├── test_narration.py            ← narration emit
│   ├── test_robot_integration_wiring.py  ← robot-side wiring smoke
│   ├── test_runtime_wiring.py       ← runtime + dispatcher wiring
│   ├── test_stage_evaluator.py      ← stage_evaluator
│   ├── test_trial_index.py          ← trial_index
│   ├── test_validators.py           ← validators module
│   └── test_verify.py               ← verify module
│
├── datasets/                        ← dataset staging (HF push origin)
│   ├── README.md                    ← describes the layout
│   └── state/harvester.state.json   ← data-harvester idempotency state
│
├── state/                           ← runtime state (gitignored content; .gitkeep+conf tracked)
│   ├── refs.conf                    ← VCS refs registry consumed by `harness refs`
│   ├── mounts.conf                  ← local mount registry consumed by `harness mounts`
│   ├── stack.json                   ← per-component up/down state written by `harness up|down`
│   ├── secrets/                     ← anthropic.key, hf_token, ... (.gitkeep-only in git)
│   ├── agents/                      ← learn.pid, learn.log, ...
│   ├── logs/stack/                  ← per-component log files
│   └── messages/                    ← small inbox for inter-skill messages
│
├── runs/                            ← per-trial output dirs (gitignored; owned by log-stream)
│   └── _eval/<ts>/                  ← `harness eval e2e` output (scenario, transcript, report.md, frames/)
│
├── vendor/                          ← read-only shallow clones (depth=1 blob:none) of upstream refs
│                                       innate-docs, graspgen, act, behavior-examples, innate-uninavid,
│                                       ros-websocket, mars-firmware, robohacks-utils
│                                       (registered in state/refs.conf; force-synced by `harness refs sync`)
│
└── .venv/                           ← uv-managed virtualenv (~283 MB; gitignored)
```

Skills and agents live OUTSIDE this tree:

```
~/skills/<name>/      SKILL.md + skill.py + SUCCESS.md + success/ + failure/ + versions/v<NNN>/
                      + eval/{scenarios,expected}.yaml + lessons.jsonl (cross-trial memory)
~/skills/_skill_eval/  canonical base evaluator — drives every skill's eval/ scenarios
~/agents/<name>/      AGENT.md + agent.py + prompts/ + tools/ + success/ + failure/
~/skills.peer/        read-only clone of peer bot's skills
~/agents.peer/        read-only clone of peer bot's agents
```

Bot identity comes from `HARNESS_BOT_COLOR` (default `marswhite`).

---

## Run the autonomous loop end-to-end

### 1. Bring up the stack

```sh
# Safe default: Redis, listeners, loggers, agents (no motion):
harness up

# Full robot loop:
harness up --with-motion
harness status                        # per-component table

# Granular:
harness up brain_harness_bridge       # one component
harness up --no-continuous            # skip the planner tier
harness down continuous               # stop the planner tier

harness llm-shim status               # if "down" → `harness llm-shim up`
harness learn start                   # 3-tier orchestrator (idempotent)
```

### 2. Run the root BT

```sh
harness start                         # default: trees/root.json
harness start --max-ticks 200000 --trace
harness start --smoke                 # trees/smoke-root.json
```

The BT does:

1. `observe-once` — ground state.
2. `parallel`: `low-ingest` ‖ `trial-loop` ‖ `janitor` ‖ `harvest`.
3. `trial-loop` (event-driven, non-blocking): `ctl.task.set` →
   `ctl.trial.start/go` → `ctl.task.complete` → `ctl.trial.stop`.
4. Continuous services pick up `ctl.task.set` via `brain_harness_bridge`
   and drive perception, planning, and the base concurrently.
5. Each `evt.attempt.failure` × 5 fires `high-skill-author`
   (see [`contracts/routes.yaml`](contracts/routes.yaml)).
6. Each `ctl.trial.stop` fires `high-postmortem` → writes per-skill
   `lessons.jsonl` so the next trial isn't cold.

### 3. End-to-end eval (VLM-reviewable)

```sh
harness eval e2e smoke                # uses contracts/eval-scenarios/smoke.yaml
harness eval list
harness eval report <ts>              # re-renders report.md for a past run
```

Output dir: `runs/_eval/<ts>/` with `transcript.jsonl`, `frames/*.jpg`
(pre + post each step, cam_1 + cam_2), and `report.md` / `report.html`
formatted as a VLM prompt — each step has Sent / Observed / Frames /
"Verdict (pending VLM review)" blocks.

### 4. Validate

```sh
harness doctor              # 0 STUB SUCCESS.md, 0 missing, 0 inventory drift
harness inventory           # canonical skill+agent list from frontmatter
harness test-cycle          # smoke-test every skill + agent
harness bt validate trees/root.json
harness bt validate trees/subtrees/trial-loop.json

redis-cli psubscribe '*'    # watch the bus
redis-cli psubscribe 'evt.attempt.*' 'skill.authored*' 'ctl.trial.*'
```

### 5. Stop

```sh
harness learn stop
harness llm-shim down
harness down continuous
harness down
```

---

## Reference repos + mounts

```sh
harness refs   list | sync | add <name> <url> [branch] | path <name>
harness mounts list | link | add <name> <abs-source> [path] | path <name>
```

Refs are **shallow clones** (`--depth=1 --filter=blob:none --single-branch`)
so disk stays small. Local edits in `vendor/<ref>/` will be **discarded**
on the next `harness refs sync` — treat them as read-only.

Optional cron to auto-sync:

```cron
0 * * * *  /home/$USER/.learning-harness/bin/harness refs sync >/dev/null 2>&1
```

---

## Overriding installers

| Tool     | Env var                         | Default                         |
| -------- | ------------------------------- | ------------------------------- |
| codex    | `HARNESS_CODEX_INSTALL_CMD`     | `npm install -g @openai/codex`  |
| openclaw | `HARNESS_OPENCLAW_INSTALL_CMD`  | `npm install -g openclaw`       |

Also set `HARNESS_NPM_PREFIX` to install into a vendored prefix
(e.g. `~/.openclaw/tools/node-v22.22.0`).

---

## Portability

No hard-coded `/home/jetson1` paths — everything uses `$HOME`. The
Jetson is the first machine this runs on, not the only one.
