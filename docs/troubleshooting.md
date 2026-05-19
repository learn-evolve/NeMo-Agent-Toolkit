# Troubleshooting

Organized by symptom. Also includes the claude-shim reference and
recovery recipes that didn't fit elsewhere.

## `harness …` not on PATH

```sh
source ~/.learning-harness/env.sh
# Make permanent:
harness shell                              # writes a `source` line to ~/.zshrc + ~/.bashrc
```

## `harness test-cycle` shows failures

Common reasons:

- **`narration_imported: Narration not imported`** — `pylib/` not on
  PYTHONPATH. Source `env.sh`.
- **`import: ModuleNotFoundError: anthropic`** — uv env missing/stale.
  `cd ~/.learning-harness && uv sync`.
- **`serve_smoke: no narration heard (verb=serve)`** — agent startup
  too slow for the 1 s window. Defer heavy imports
  (see `mid-corrector`'s `_ensure_client()`).
- **`docstring: missing markers`** — add `Success:`, `Failure:`,
  `Metrics:` blocks to the skill's `skill.py` docstring.

## `harness start` fails immediately

```sh
harness bt validate ~/.learning-harness/learning-harness/root.json
# If FAIL: fix the JSON.
```

If validate passes but start crashes:

```sh
python3 ~/skills/bt-runner/skill.py run-tree \
  ~/.learning-harness/learning-harness/root.json --trace --max-ticks 50
```

`[tick N] root → STATUS` per tick; failing leaf appears in narration.

## No `act.cmd` reaches the robot

Two layers:

1. **Are bus messages being published?**

   ```sh
   redis-cli psubscribe 'act.cmd' &
   harness bt run learning-harness/smoke-root.json
   ```

   If you see payloads → LOW tier is healthy.

2. **Is `low-executor` forwarding to ROS?**

   The ROS bridge half of `low-executor` is **stubbed** — it validates
   `ctl.plan.amend` but doesn't republish `act.cmd` to ROS topics. The
   bot won't move from BT publishes alone; trials still need the
   obs_bridge ROS-side action client (`maurice_arm_planner` etc.)
   wired through `innate-os/ros2_ws/src/cloud/`.

   See `docs/info/INTERFACING.md §7.1`.

## `mid-corrector` not firing

```sh
ps aux | grep mid-corrector
redis-cli psubscribe 'ctl.plan.amend' 'evt.annotate' 'evt.log' &

python3 -c "
import os
key = os.environ.get('ANTHROPIC_API_KEY')
print('env  ANTHROPIC_API_KEY set:', bool(key))
fp = os.environ.get('HARNESS_ANTHROPIC_API_KEY_FILE')
print('file path:', fp)
if fp:
    from pathlib import Path
    p = Path(fp).expanduser()
    print('  exists:', p.exists(), 'len:', len(p.read_text().strip()) if p.is_file() else 0)
"
```

If the agent narrates `anthropic_unauth`, the key didn't resolve.
Mid-corrector only narrates once per session.

## `harness start` runs but no trial dir appears

`log-stream` opens the dir on `ctl.trial.start`. If
`runs/exp-*/trials/` is empty:

```sh
redis-cli psubscribe 'ctl.trial.start' &
grep -A3 '"ctl.trial.start"' ~/.learning-harness/contracts/routes.yaml
harness status | grep low-ingest
```

The default `root.json` runs `low-ingest serve` as the first child of
the parallel.

## `bag-recorder` not recording

```sh
which ros2                                 # must exist
echo $ROS_DISTRO                           # ROS sourced?
```

If `ros2` isn't on PATH, bag-recorder narrates `bag.skipped reason=no_ros2`. Source ROS humble + the innate-os overlay:

```sh
source /opt/ros/humble/setup.bash
source ~/innate-os/ros2_ws/install/setup.bash
```

If ros2 is sourced but no `bag/` dir appears:

```sh
TRIAL_DIR=~/.learning-harness/runs/exp-.../trials/...
cat "$TRIAL_DIR/bag.pid"
ps -p $(cat "$TRIAL_DIR/bag.pid")
cat "$TRIAL_DIR/bag.log"                    # look for "topic not found"
```

Topic-not-found is the usual culprit. Override `HARNESS_BAG_TOPICS`
with a list confirmed via `ros2 topic list`.

## HF push not happening

```sh
echo $HF_TOKEN | head -c 8                  # should print "hf_…"
redis-cli psubscribe 'evt.log' | grep episode
```

Expect `episode.push.deferred owner=janitor` in default mode. For
immediate push: `HARNESS_HF_PUSH_PER_TRIAL=1`.

Confirm the janitor is ticking — tail `evt.log` for
`janitor.cycle.start`/`done`. Hourly by default; manual drain in
[`data-pipeline.md`](data-pipeline.md#running-the-janitor-manually).

## Disk filling up

Janitor's prune phase only runs after `.hf_verified`. If HF is
unreachable, pruning halts:

```sh
find ~/.learning-harness/runs -name "trial.json" -printf "%h\n" | \
  while read d; do
    [ -f "$d/.hf_verified" ] || echo "$d"
  done | wc -l
```

Mitigations:
- `huggingface-cli whoami` — confirm HF reachable
- Force a drain (see data-pipeline)
- Last resort: `harness bt run` a one-shot `push_and_prune` with
  `dry_run=true` to inventory

## Schema validation fails

`harness bt validate <tree.json>` prints the error path. Common:

- **`children` empty** — composites need `minItems: 1`. Add a leaf.
- **Unknown `type`** — see `contracts/bt.schema.json#Node.oneOf`.
- **`additionalProperties`** — every leaf has a closed shape.
- **Subtree cycle** — a subtree referenced by another referencing the
  first. Caught at compile time.

## `evt.attempt.failure` 5-streak doesn't fire skill-author

It does — but `high-skill-author` is **Phase A stub**. The agent
receives the invocation, narrates `skill.authored.skipped`, doesn't
write a skill. By design.

```sh
redis-cli psubscribe 'evt.log' | grep skill.authored
```

If you see `skill.authored.skipped`, the routing works. The
`on-streak: {count: 5}` resets on any non-matching message between
failures.

## A specific skill leaf fails immediately

```sh
python3 ~/skills/<name>/skill.py <args>     # what does it print?
```

Common: `timeout_s` too small. Default 30s — Opus or OpenEvolve leaves
*will* hit it. Set `timeout_s: 1800` explicitly.

## `redis: Connection refused`

Means the bus container isn't running:

```sh
docker ps --format '{{.Names}}' | grep harness-redis
harness up redis
sleep 4
redis-cli -h 127.0.0.1 -p 6379 ping        # PONG
```

`docker-compose.redis.yml` lives at
`~/innate-os/docker-compose.redis.yml`. `harness up` waits up to
`HARNESS_REDIS_WAIT_S` (default 90s) for a ping. With Redis down, every
harness skill except `maurice_bringup` exits FATAL within ~5s.

## `inspect_scene` returns `inspector_unreachable`

Either the brain_client isn't running, or the VLM call timed out:

```sh
ros2 node info /brain_client_node 2>&1 | head -3
ros2 topic info /brain/chat_in
ros2 topic info /brain/chat_out
```

If brain_client is dead, restart `maurice_bringup`:

```sh
harness restart maurice_bringup
```

If brain_client is alive but `inspect_scene` still times out, the cloud
endpoint (`wss://agent-v1.innate.bot`) may be unreachable. Confirm:

```sh
curl -sS -o /dev/null -w "  http_code=%{http_code}\n" --max-time 6 \
  https://agent-v1.innate.bot/
# 426 Upgrade Required = endpoint healthy
```

`inspector_unreachable` is non-fatal — the recommended posture is to
treat an unverified outcome as a downgrade to FAILURE so the
per_attempt loop retries.

## Sampling controller stalls — arm not moving

Possible causes:

1. **No target published.** Sampling_controller's IDLE state needs
   either a `ctl.task.set` (focus color) or a direct
   `ctl.goal.override`. Confirm:

   ```sh
   redis-cli get ctl.goal.override:last
   redis-cli get ctl.task.set:last
   ```

2. **Joint-2 coupled clamp.** Maurice's J2 is clamped to `-0.5` when
   J1 is near zero. If the idle/extended pose triggers the clamp, the
   arm just sits. Check `state/logs/stack/continuous-maurice_bringup.log`
   for `Joint2 limited due to joint1=...` warnings.

3. **EE stuck.** `vlm_depth_guide` detects this after >5 s of zero
   end-effector displacement with a held target. Tail
   `state/logs/stack/continuous-vlm_depth_guide.log`. If the VLM
   doesn't respond, claude-shim may be down.

4. **LOOK_AROUND deadline not set.** The new LOOK_AROUND state fires
   on `ctl.task.set`. If the controller's focus_listener thread isn't
   running, no transition. Confirm Redis is up.

## Where to file context when escalating

A failure report wants:

- The exact command that triggered it (with env vars set)
- `harness status` output at the time of failure
- The trial dir (if a trial was running): `runs/exp-<id>/trials/<id>/`
- `evt.log` and `narration.jsonl` tails — last 50 lines of each
- `harness test-cycle` output to confirm baseline health

That bundle reproduces almost every issue without back-and-forth.

---

# claude-shim reference

A tiny Python (std-lib only) HTTP server that speaks the OpenAI Chat
Completions API and dispatches to the locally-installed `claude` CLI.
Lets any tool that talks OpenAI (OpenEvolve, LiteLLM clients, LangChain
`ChatOpenAI` with custom `base_url`, …) drive Claude without an
Anthropic API key — uses whatever auth the CLI already has.

Implementation: `bin/claude-shim` (≈290 LOC).

## TL;DR

```sh
harness claude-shim up                    # default 127.0.0.1:11435
curl http://127.0.0.1:11435/v1/models | jq
harness claude-shim ping                  # /health probe
harness claude-shim down
```

Set `api_base = "http://127.0.0.1:11435/v1"` and any non-empty
`api_key` in your OpenAI client.

## Subcommands

| Subcommand | Effect |
|---|---|
| `harness claude-shim up` | Start (background; pidfile under `state/agents/`) |
| `harness claude-shim down` | Stop |
| `harness claude-shim status` | Up/down + URL + model |
| `harness claude-shim ping` | `GET /health` |
| `harness claude-shim logs [N]` | Tail `state/logs/stack/claude-shim.log` |
| `harness claude-shim url` | Print the `http://…` base URL |

## HTTP endpoints

| Method | Path | Notes |
|---|---|---|
| `GET` | `/health` | `{"ok": true, "service": "claude-shim"}` |
| `GET` | `/v1/models` | Lists `claude-opus-4-7`, `claude-sonnet-4-6`, `claude-haiku-4-5`, plus `opus`/`sonnet`/`haiku` aliases |
| `POST` | `/v1/chat/completions` | OpenAI chat-completion request/response. Streaming (`"stream": true`) supported. |

## Request flow

1. Client POSTs `{model, messages: [{role, content}, …]}`.
2. Shim flattens messages into a single user prompt (system messages
   collapsed via `--system-prompt`), then spawns:

   ```
   claude -p --output-format json --no-session-persistence \
     --model <model> --system-prompt "<system>" \
     --max-budget-usd 5.0
   ```

   piping the user prompt on stdin.
3. The `claude` CLI returns a JSON envelope; the shim re-shapes into
   an OpenAI `chat.completion` and returns 200.

Token usage from the Claude side is forwarded as
`usage.prompt_tokens`/`completion_tokens`.

## Configuration

| Env var | Default | What it sets |
|---|---|---|
| `CLAUDE_SHIM_HOST` | `127.0.0.1` | bind host |
| `CLAUDE_SHIM_PORT` | `11435` | bind port |
| `CLAUDE_SHIM_MODEL` | `claude-sonnet-4-6` | default model when request omits one |
| `CLAUDE_SHIM_BUDGET_USD` | `5.0` | hard ceiling per call (`0` disables) |
| `CLAUDE_SHIM_BIN` | `claude` | which `claude` binary to spawn |
| `CLAUDE_SHIM_LOG_LEVEL` | `INFO` | Python logging level |

## Tool use during shim calls

`claude -p` is **not** restricted to text-only output — it has the full
Claude Code tool set (`Read`, `Bash`, `WebSearch`, `WebFetch`, …)
during the call. The shim returns only the final assistant text, but
tool use happens "inside" that assistant turn. This is what makes
`harness oe stuck` powerful: each OpenEvolve cycle the LLM can read
files in `oe-skills/stuck/context/` and WebSearch the exact error
before emitting its diff.

To disable tools for a particular client, fork the spawn line in
`bin/claude-shim` (`ClaudeRunner.run`) and add `--disallowedTools "*"`.

## Consumers

- `harness oe …` — every OpenEvolve cycle
- `vlm_depth_guide` — Cartesian correction VLM
- `vlm-labeler` — YOLO crop labeling (Haiku 4.5)
- `bt-author` v2 — refinement patches (Haiku by default)
- Any client that speaks OpenAI Chat Completions

See [`architecture.md`](architecture.md) for where it sits in the cloud
endpoint inventory.
