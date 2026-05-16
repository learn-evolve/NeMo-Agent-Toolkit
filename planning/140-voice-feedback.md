# 18. Voice + always-on Claude user feedback

The bot speaks. The bot listens. A long-lived Claude process always has the floor and can intercept anything.

### 18.1 Voice stack

Per bot, one `voice_agent.py` (new, `innate-os/agents/`):

| Direction | Component | Default                                              |
| --------- | --------- | ---------------------------------------------------- |
| out (TTS) | Piper or Coqui XTTS (local, GPU-light)               | `piper` model `en_US-amy-medium` (~60 MB, real-time on Orin) |
| in (STT)  | Whisper.cpp (`base.en` or `small.en`)                | `base.en` (~140 MB, near-real-time)                  |

Audio buses (local Redis):

| Channel              | Direction        | Payload                                                        |
| -------------------- | ---------------- | -------------------------------------------------------------- |
| `voice.say`          | any → voice_agent | `{text, voice?, urgency: "low"|"normal"|"interrupt"}`         |
| `voice.heard`        | voice_agent → any | `{text, ts, lang, vad_conf, src_bot_or_user}`                  |
| `voice.muted`        | controller       | bool toggle (e.g. while listening for narration)               |

Push-to-talk: hardware button on Maurice can publish `voice.listen.start` / `voice.listen.stop` to bound the STT context window.

### 18.2 "Out loud" = real audio, not network

Narration from the watcher is **spoken** — not just JSON over MQTT. The worker hears the watcher with its mic, then `voice_agent` posts to `voice.heard` for downstream consumption. This gives the user a window into the loop: they hear it too.

To avoid runaway feedback loops (worker repeats what watcher just said), the speaker injects an inaudible marker (or simply: voice_agent filters its own TTS output via timestamp suppression).

### 18.3 Always-on Claude (user-feedback daemon)

A long-running Claude process per bot subscribes to `voice.heard` and is the *only* thing that can write to `evt.user_directive`:

```
voice.heard   ─────►  filter (is this addressed to me? wake word / user voice)
                                │
                                ▼
                       Claude session (kept warm, prompt-cached)
                                │
                                ▼
                       evt.user_directive  {kind, target, params}
                                │
                                ▼
                       Trial Runner / Planner consumes
```

Daemon implementation: `agents/feedback_daemon.py`, talks to Claude via the Anthropic SDK with **prompt caching** so the long system prompt (rules, current exp_id, skill manifest) stays warm. Cheap model tier (Haiku) for triage; escalates to Opus for plan edits.

Cost guard: per-day token cap (`HARNESS_FEEDBACK_DAILY_TOKENS`, default 1M). When exceeded, daemon downgrades to pattern-match-only mode.

User directive kinds:

```jsonc
{ "kind": "pause_trial",  "target": "current" }
{ "kind": "edit_plan",    "target": "exp-…", "patch": {"trials":[{"add":{...}}]} }
{ "kind": "say",          "target": "peer-bot", "text": "stop, you're hitting the cord" }
{ "kind": "promote",      "target": "exp-…",  "to": "main", "ack": "human" }
{ "kind": "freeze_skill", "target": "pick_socks", "reason": "regression observed" }
```

The directive itself is logged and visible in the next consolidator pass — Claude knows what the user said and can use it as judgment ground truth.

### 18.4 Wake-word & disambiguation

Default wake-word: the bot's display name ("Maurice"). The user can say "Maurice, …" to address bot-01; "Hey both, …" addresses both. The daemon also accepts text via `~/.learning-harness/ipc/feedback/inbox/*.txt` (§19).

---

## 36. Live Claude orchestration — `/loop`, `Monitor`, `schedule`

Claude Code natively supports patterns that change parts of §18 and §29:

- **`/loop`** — a Claude session that runs an iteration, then either waits `interval` or calls `ScheduleWakeup` with its own pacing. Effectively a long-running daemon with judgment.
- **`Monitor`** — streams stdout from a background process. Every line is a notification Claude reacts to. Useful for tailing the event bus without polling.
- **`Bash run_in_background: true` / `Agent run_in_background: true`** — spawns background work; Claude is notified at completion (and via Monitor while running).
- **`CronCreate` / scheduled routines** — recurring remote agents on cron.
- **`Skill` invocation** — Claude can invoke a skill (e.g., `/security-review`) inline.

Implication: several "always-on" pieces of the harness become **/loop Claude sessions plus tail scripts**, not custom Python daemons.

### 36.1 What Claude /loop *is* and *isn't* good for

Good:

- Strategic-tier work that needs judgment: consolidation, plan editing, PR descriptions, surprising-event triage.
- Long-running narrative coherence (the loop knows what happened earlier this session).
- React-to-events that arrive at < 1 Hz where seconds of latency is fine.
- Parallel sub-agents via `Agent` calls when each chunk is independent.

Not good:

- Per-tick decisions (Ollama tier).
- High-throughput labeling (use Codex one-shots or local classifiers).
- Anything that has to survive a rate-limit hiccup (Anthropic shared rate limits across sessions).
- Anything sub-second (network + model time dominate).
- Hard-realtime control (never).

Concretely: **a /loop Claude is the always-on Claude from §18.3. The "feedback daemon" we were going to build in Python becomes a /loop prompt plus a small tail script.**

### 36.2 Pattern A — always-on feedback /loop

Replaces `feedback_daemon.py`.

```sh
# In a long-running terminal on the host:
claude
> /loop                 # no interval — self-paced
> You are the always-on feedback Claude for bot ${HARNESS_BOT_ID}.
> Each iteration:
>   1. Bash: redis-cli --json pop voice.heard.queue (or read newest line via Monitor of psubscribe).
>   2. Bash: ls -t ipc/feedback/inbox/ | head -1   (process oldest unhandled)
>   3. Bash: tail-n=1 runs/<active>/log.jsonl     (current trial state)
>   4. If a user directive is implied, write a JSON to ipc/harness/inbox/ matching schema X.
>   5. Otherwise ScheduleWakeup with delay tuned to whether the bot is currently in a trial (300–600 s idle, 60 s during a trial).
> Bright lines:
>   - never write to runs/*/episode.h5 or to state/experiments.sqlite
>   - never write skill code (Codex's job)
>   - if you propose a plan change, write it to ipc/harness/inbox as an evt.user_directive
```

ScheduleWakeup re-triggers Claude with the same prompt. The loop is persistent across iterations because Claude Code preserves conversation context.

Cost discipline: the prompt is short; the runtime state lives on disk (Claude re-reads what it needs each iteration); prompt caching makes the prefix free.

### 36.3 Pattern B — event-reactor /loop with Monitor

For low-frequency reaction to bus events (trial completion, safety abort, near-miss):

```sh
# Background tail of interesting events
claude
> Bash run_in_background: true
>   redis-cli psubscribe 'trial.success' 'trial.failure_*' 'safety.abort' 'cord.abort' 'peer.divergence'
> Monitor that background shell.
> On each line:
>   - if event is trial.success: append to ipc/harness/inbox/ a 'consolidate_request' for that trial
>   - if event is safety.abort: classify via Haiku, append a 'triage_request' to ipc/harness/inbox/
>   - if event is peer.divergence: open an issue via gh CLI
```

The Monitor tool delivers each new line as a notification; Claude reacts in real time without busy-looping.

This **replaces the polling loop** I would otherwise have written in Python.

### 36.4 Pattern C — scheduled consolidator routine

For hourly / daily / per-experiment-batch work, use `CronCreate` (or the `/schedule` skill):

```sh
# Run consolidator on whatever experiments finished in the last hour.
CronCreate "0 * * * *" "harness exp consolidate-recent --since 1h"
```

The CLI command itself can either run a deterministic consolidator (Python) or launch a Claude `Agent` call with a templated prompt. I'd lean **Claude Agent** for the consolidation pass (judgment-heavy), **Python** for the bookkeeping.

### 36.5 Pattern D — parallel sub-agents for the 10-agent build

Already implied in §24.3 — single message with 10 `Agent` tool uses, each with `subagent_type: "general-purpose"`, distinct `prompt`, `isolation: "worktree"`. They run in parallel. I get a notification when each completes.

This is the *actual mechanism* for §24's "spawn 10 in parallel" — not aspirational.

### 36.6 Pattern E — interrupting Claude itself

If a Mode H fires while Claude /loop is mid-iteration, we want Claude to *notice* but not *block* the interrupt. The interrupt is handled by the reflexive layer; Claude is informed.

Mechanism:

- The interrupt's `interrupt.fired` event publishes on Redis.
- The /loop Claude has a Monitor on `interrupt.*`.
- On notification, the next /loop iteration starts with that event in its context.
- Claude can then narrate ("Maurice has retreated to safe pose because of a self-collision warning"), ask Codex to open an issue, or update an experiment plan.

Crucially, **Claude is never in the abort path**. The bot stops because of safety envelope + reflexive dispatcher. Claude finds out and reasons about it.

### 36.7 Pattern F — Claude streams its plan

When Claude generates a long plan (50 trials, each with conditions), we can stream the response and start running early trials while later ones are still being generated. The Anthropic SDK supports this.

Concretely: planner emits trials in order; `ExperimentPlan.trials` is a generator. The Trial Runner can pull `next()` while Claude is still emitting. We cap the look-ahead at 2–3 trials to avoid acting on a half-finished plan.

This is an optimization — not critical for v0, but powerful once plans get larger.

### 36.8 Limits and failure modes

| Concern                                  | Mitigation                                                                       |
| ---------------------------------------- | -------------------------------------------------------------------------------- |
| Anthropic rate limit (parallel /loops)   | Per-bot one feedback /loop, one event-reactor /loop. Consolidator/PR are scheduled, not always-on. |
| Context exhaustion in /loop              | Each iteration explicitly compacts state to disk; restarts read state back. The /loop's running context is small. |
| /loop session dies                       | Systemd unit `claude-loop@<name>.service` restarts. State on disk means resume is clean. |
| Wake delay too long during emergency     | Emergencies don't go through /loop. They're reflexive. /loop is informed after the fact. |
| Hidden cost                              | Per-day token cap (already in §18); operator dashboard surfaces spend.           |
| Skill not yet available                  | /loop and /schedule are documented as available skills; if not, fall back to systemd + cron + a Claude one-shot subprocess (see §36.9). |

### 36.9 Fallback if /loop is not viable

If we hit the wall on /loop (rate, context, instability), the fallback is exactly the design we already have in §18 + §29: a Python daemon that opens an Anthropic SDK session per request, uses prompt caching for the system prefix. Slightly more code, no behavioral difference.

We commit to /loop **for development** (fast to iterate), with the daemon as the **production** fallback target. Both speak the same IPC schema, so swapping is one file.

### 36.10 What this changes in the build plan

Stages affected:

- **Stage E (Voice + always-on Claude)** simplifies: instead of writing `feedback_daemon.py` from scratch, write the /loop prompt and a small `feedback_tail.py` that emits to Redis. Acceptance test changes accordingly.
- **Stage B.4–B.5 (planner, consolidator)** keeps the Anthropic SDK path; /loop is added on top during Stage E.
- **Stage G (peer coord)** unchanged; cross-bot still uses MQTT, not Claude.

Spine additions:

- `harness_control/live.py` — helpers: `read_event_line()`, `write_directive(...)`, `compact_state()` — to make /loop prompts short and stateless.
- A documented prompt template `prompts/feedback_loop_v1.md` that gets fed to `/loop`.

### 36.11 The fast LLM is *not* a /loop

To be unambiguous: Ollama runs **not** as a /loop. It's a per-tick HTTP call. /loop is a Claude pattern only. The fast tier remains pure HTTP+Ollama; the strategic tier uses /loop where it helps.

---

---

