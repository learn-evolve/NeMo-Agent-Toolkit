# HOW TO RUN

Detailed command reference for `.learning-harness`. Every command is copy-paste
runnable; `$` prompts are operator commands, no `$` means continuation.

For architecture see [`README.md`](README.md). For the autonomous-learning
flow see [`docs/LOOP.md`](docs/LOOP.md).

---

## 0. First-time setup

```sh
# Install uv (Python package manager).
pip install --user uv

# Bootstrap: detect tools, install missing, uv sync, link skills/agents,
# wire shell. Idempotent — safe to re-run.
~/.learning-harness/setup.sh

# Reload shell so `harness` is on PATH.
exec $SHELL -l

# Verify.
harness status
harness doctor                       # exits non-zero on any problem
```

`harness doctor` is the single source of truth for "is this rig wired
correctly?" — it gates on STUB SUCCESS.md, missing eval starters,
inventory drift, schema correctness, ingest framework wiring.

---

## 1. Daily bring-up

### Safe default — bus + listeners + agents (NO motion)

```sh
harness up                           # redis → sensors → low-tier daemons → MID agents
harness status                       # per-component table
harness learn start                  # 3-tier orchestrator (low-ingest router)
```

This brings the rig to "online + waiting": every bus daemon alive, the
HIGH-tier reasoning agents are spawn-eligible, but no motion stack and
no BT runner. The robot won't move until you say so.

### Full robot loop — motion + planners + BT

```sh
harness up --with-motion             # adds maurice_bringup + planners + bt-runner
harness start                        # launch the root BT (trees/root.json)
# or:
harness start --smoke                # short tree (trees/smoke-root.json)
harness start --max-ticks 200000 --trace   # long horizon + per-tick trace
harness start --quiet                # silence /brain/tts (narration topic stays on)
```

### Granular control

```sh
harness up brain_harness_bridge      # bring up one named component
harness up --no-continuous           # skip the planner tier
harness down continuous              # stop the planner tier
harness restart narrator             # stop + start one component
harness logs low-ingest --tail 200   # view a component's log
```

### LLM shim (always needed; provides on-device model access)

```sh
harness llm-shim status              # if "down":
harness llm-shim up
harness llm-shim ping                # round-trip check
harness llm-shim url                 # print the URL
```

---

## 2. The continual-learning loop

Once `harness up` and `harness learn start` are running, the loop runs
autonomously. Here's how to drive it manually for testing:

### Issue a verbal task

```sh
# Speaking out loud works (via voice_router), or:
redis-cli publish ctl.voice.task '{"task": "pick up the red cup"}'
```

### Watch the bus

```sh
redis-cli psubscribe '*'                                   # everything
redis-cli psubscribe 'evt.attempt.*' 'ctl.trial.*'         # autonomy events
redis-cli psubscribe 'evt.eval.*' 'evt.skill.*'            # learning events
redis-cli psubscribe 'evt.vlm.*'                           # VLM calls
```

### Inspect a trial after it runs

```sh
ls runs/exp-default/trials/                                # all trials
TRIAL=$(ls -t runs/exp-default/trials/ | head -1)
cat runs/exp-default/trials/$TRIAL/summary.md              # postmortem
cat runs/exp-default/trials/$TRIAL/proposal.md             # proposed change
cat runs/exp-default/trials/$TRIAL/proposal.diff           # the diff
```

### Inspect cross-trial memory

```sh
cat ~/skills/<skill-name>/lessons.jsonl | jq .             # one record per trial × skill
```

### Trigger HIGH-tier agents manually

```sh
# Force a planner replan:
harness learn replan

# Force a postmortem (off-robot):
~/agents/high-postmortem/agent.py once <trial-dir>

# Force the skill-author to draft a new skill or BT subtree:
redis-cli publish ctl.agent.high-skill-author.invoke '{
  "channel": "manual",
  "payload": {
    "task": "describe the new behavior you want",
    "trial_id": "optional-trial-id"
  }
}'
```

---

## 3. Per-skill evaluation

Every skill carries its own `eval/scenarios.yaml` + `eval/expected.yaml`.
The base `_skill_eval` skill runs them and produces a VLM-readable
report + lessons.jsonl record + (if configured) an HF push.

```sh
# Run one skill's eval:
harness skill-eval run inspect_scene

# Run every skill that has an eval/ dir:
harness skill-eval all

# List past runs:
harness skill-eval list

# Re-render a past run's report:
harness skill-eval report inspect_scene <ts>
```

### Output layout per run

```
runs/_skill_eval/<skill>/<ts>/
  scenario_run.jsonl          # one record per scenario
  bus_capture.jsonl           # every bus msg seen during the run
  frames/                     # captured JPEGs (cam_1 + cam_2 × pre/post each scenario)
  report.md                   # human + VLM-readable
  summary.json                # machine-readable
  manifest.json               # HF push manifest (datetime, score, rosbag refs, …)
  bundle.json                 # LLM ingestion bundle (after `harness ingest`)
  ingest_prompt_codex.txt
  ingest_prompt_claude.json
```

A lessons.jsonl record is appended automatically:

```
~/skills/<skill>/lessons.jsonl     # newest record last
```

### Author a new eval for a skill

```sh
mkdir -p ~/skills/<skill>/eval
$EDITOR ~/skills/<skill>/eval/scenarios.yaml
$EDITOR ~/skills/<skill>/eval/expected.yaml
# template:
cat ~/skills/_skill_eval/EVAL_TEMPLATE.md
```

---

## 4. LLM ingestion (Codex + Claude)

After an eval run, bundle the artifacts into LLM-readable prompts:

```sh
# Bundle the latest run for a skill, for both targets:
harness ingest bundle inspect_scene --target both

# Specific run timestamp:
harness ingest bundle inspect_scene --ts 20260523T030838Z

# Submit to the on-device shim (Codex chat-completions + Claude messages):
harness ingest submit inspect_scene 20260523T030838Z --target both

# Bundle every recent eval run:
harness ingest bundle-all --since 2026-05-23T00:00:00Z
```

The submit step writes the model's response next to the run dir:

```
runs/_skill_eval/<skill>/<ts>/ingest_codex.json
runs/_skill_eval/<skill>/<ts>/ingest_claude.json
```

If the shim is down, `submit` is a no-op (writes the bundle to disk and
reports the failure cleanly). Re-run when the shim is back.

---

## 5. HuggingFace push (per-eval, datetime + manifest + rosbag clips)

Auto-pushed on every eval-run completion (unless disabled). Manual:

```sh
# Push the latest eval run for a skill:
harness hf skill-eval inspect_scene

# Specific timestamp:
harness hf skill-eval inspect_scene --ts 20260523T030838Z

# Dry-run (don't upload, just print the plan):
harness hf skill-eval inspect_scene --dry-run

# Skip the rosbag clip even if one exists:
harness hf skill-eval inspect_scene --no-bag

# Disable all HF pushes (env var):
export HARNESS_HF_OFF=1                   # disables both trial + eval push
export HARNESS_HF_EVAL_OFF=1              # disables only eval push (trial still pushes)
```

### Per-trial HF push (separate from per-eval)

```sh
harness hf trial runs/exp-default/trials/<trial-id>
harness episode close runs/exp-default/trials/<trial-id>     # same thing, friendlier name
```

### What's in the eval manifest

```
runs/_skill_eval/<skill>/<ts>/manifest.json
  skill, ts_iso, ts_unix, harness_head, skills_head,
  prompt_summary, outcome, score, failure_mode,
  scenario_count, bus_msg_count, frame_count,
  rosbag_clips: [...],
  lessons_record: {trial_id, ts, outcome, failure_mode, summary, score, model}
```

Schema enforced by `contracts/hf_eval_manifest.schema.json`.

---

## 6. Reboot persistence (systemd)

```sh
# One-time install:
sudo cp ~/.learning-harness/systemd/learning-harness.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable learning-harness.service
sudo systemctl start learning-harness.service

# Inspect:
sudo systemctl status learning-harness.service
sudo journalctl -u learning-harness.service -f

# Edit autostart options:
sudo systemctl edit learning-harness.service
# uncomment Environment=HARNESS_BOOT_AUTOSTART_MOTION=1 to bring motion up on boot
```

Boot-time bring-up log:

```
/var/log/learning-harness-bringup.log
# fallback if /var/log is not writable:
~/.learning-harness/state/logs/boot.log
```

### Probe boot readiness manually

```sh
harness boot-ready                   # one-shot snapshot
harness boot-ready --timeout 120     # wait up to 120s for all green
# exit codes: 0=all up, 1=partial, 2=timeout, 3=preconditions missing
```

---

## 7. End-to-end validation

```sh
harness doctor                                                 # full sanity
harness inventory                                              # all skills + agents from frontmatter
harness inventory --json | jq                                  # machine-readable
harness test-cycle                                             # smoke every skill + agent
harness bt validate trees/root.json                            # tree schema
harness bt validate trees/subtrees/trial-loop.json
harness eval e2e smoke                                         # bus + screenshot smoke
.venv/bin/pytest tests/ -x --tb=short                          # pytest suite (50 tests)
```

---

## 8. Debugging

```sh
# What's running and what isn't:
harness status

# Tail logs:
harness logs <component> --tail 200
harness logs continuous.bt-runner --tail 1000

# Inspect one bus channel:
redis-cli psubscribe 'ctl.task.*'

# Read the last :last cache for a channel:
redis-cli get 'obs.proprio:last' | jq

# Watch authoring events:
redis-cli psubscribe 'evt.skill.authored*' 'skill.authored*'

# Watch eval events:
redis-cli psubscribe 'evt.eval.*'

# Watch VLM calls (summaries only — full text is in runs/_logs/vlm/):
redis-cli psubscribe 'evt.vlm.call'

# Inspect a past VLM call's full prompt + response:
ls runs/_logs/vlm/ | tail
cat runs/_logs/vlm/<ts>-<skill>-<hash>.txt

# Run a specific skill directly with --help:
python3 ~/skills/<name>/skill.py --help
```

---

## 9. Per-skill testing (no robot needed)

```sh
# Lint + smoke import:
python3 ~/skills/<name>/skill.py --help

# Run its eval (needs Redis):
harness redis up
harness skill-eval run <name>

# View the report:
cat runs/_skill_eval/<name>/<ts-newest>/report.md

# Bundle for Codex/Claude:
harness ingest bundle <name>

# Ask a model what's wrong:
harness ingest submit <name> <ts> --target both
cat runs/_skill_eval/<name>/<ts>/ingest_claude.json | jq
```

---

## 10. Refs + mounts (read-only external code)

```sh
harness refs list                            # show + current rev
harness refs sync                            # force-sync all (shallow, depth=1)
harness refs sync innate-docs                # one ref
harness refs add <name> <url> [branch]
harness refs path innate-docs                # print absolute path

harness mounts list                          # local symlink mounts
harness mounts link                          # (re)create symlinks
```

---

## 11. Tear-down

```sh
harness learn stop
harness llm-shim down
harness down continuous                      # stop motion + planner tier
harness down                                 # stop everything

# Reboot persistence:
sudo systemctl stop learning-harness.service
sudo systemctl disable learning-harness.service     # don't autostart on next boot
```

---

## 12. Common environment variables

| Var | Default | Effect |
|---|---|---|
| `HARNESS_ROOT` | `~/.learning-harness` | Repo location |
| `HARNESS_SKILLS_ROOT` | `~/skills` | Where skills live |
| `HARNESS_AGENTS_ROOT` | `~/agents` | Where agents live |
| `HARNESS_BOT_COLOR` | `marswhite` | Peer-clone identity |
| `HARNESS_REDIS_URL` | `redis://127.0.0.1:6379/0` | Bus location |
| `HARNESS_LLM_SHIM_URL` | `http://127.0.0.1:11435` | Local model shim |
| `HARNESS_NARRATOR_QUIET` | `0` | `1` silences `/brain/tts` (narration topic still publishes) |
| `HARNESS_HF_OFF` | `0` | `1` disables ALL HF pushes |
| `HARNESS_HF_EVAL_OFF` | `0` | `1` disables eval HF push (trial push still on) |
| `HARNESS_INGEST_ENABLE_SUBPROCESS` | `1` (when agents are up) | `0` blocks HIGH-tier spawning |
| `HARNESS_UP_WITH_MOTION` | `0` | `1` lets `harness up` bring motion stack up |
| `HARNESS_BOOT_AUTOSTART_MOTION` | `0` | systemd-only: bring motion up on boot |
| `HARNESS_BAG_TOPICS` | (default 22-topic set) | Override bag-recorder topic list |
| `HARNESS_BAG_QOS_OVERRIDES` | unset | Path to ros2 bag QoS overrides YAML |
| `HARNESS_BAG_MIN_DURATION_S` | `2.0` | Floor on per-trial bag duration |
| `HARNESS_HF_EVAL_REPO` | `innate-inc/skill-eval-runs` | HF dataset for eval pushes |
| `HARNESS_HF_EVAL_BAG_CAP_MB` | `100` | Max rosbag clip size pushed per eval |
