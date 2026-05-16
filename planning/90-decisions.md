# 13. Open decisions for you to confirm

These shape the build; I'll wait on these before writing code.

1. **Local LLM choice for the fast executor.** Top candidates on Orin: `Qwen2.5-3B-Instruct` (good w/ tool-calling), `Llama-3.2-3B`, or a small VLA when ready. Default plan: **Ollama as the runtime** (`HARNESS_OLLAMA_URL=http://127.0.0.1:11434`), model id in env. Confirm Ollama or pick a different runtime (TGI, vLLM, llama.cpp, MLC).
2. **Redis vs ZMQ.** I went with **Redis** per your message. If you'd rather skip a broker, ZMQ XPUB/XSUB is straightforward — but the logger benefits a lot from Redis pattern subscribe and keyspace TTLs.
3. **Where does Claude run.** Default: **host (this machine, claude CLI)**. The harness calls `claude` non-interactively for planner/consolidator. Alternative: Anthropic SDK with prompt caching — more cost-efficient but loses CLI's session memory and skills. I lean toward calling the SDK from Python for planner (deterministic, cached); CLI for any free-form consolidation work.
4. **Initial fast-loop rate.** I have 10 Hz / 1 Hz as defaults, all configurable. Confirm or change.
5. **`obs_bridge` package location.** I put it in `ros2_ws/src/cloud/obs_bridge/`. Cloud feels like the wrong neighborhood (the bridge is local). The right slot is probably `ros2_ws/src/maurice_bot/` — but you said no edits outside `cloud/`. Confirm I should keep it in `cloud/`, or relax that constraint for **just this one package**.
6. **PR auto-open threshold.** Default proposed: +10 percentage points success rate over baseline AND n_eval ≥ 20. Tunable in `evolution/policies.py`. Confirm or pick numbers.
7. **HF repo namespace.** Default `innate-inc/skill-<name>`. Confirm org name + visibility (private vs public datasets/models).
8. **Rosbag storage.** Default proposed: Backblaze B2 if creds present, fallback local archive. Acceptable, or do you want HF LFS / S3 by default?
9. **Reset is a skill or a primitive?** I'm assuming each skill defines its own `reset.py`. Alternative: a shared `skills/_reset/` that handles arm-home + scene-reset. The Claude planner needs to know which exists when generating reset commands.
10. **Manual approval gate.** `innate_training_node` already gates training runs on approval. Should the harness's "promote to PR" similarly gate, or only the human-merge step? My recommendation: keep training approval as-is; harness auto-opens PRs but never auto-merges.

---

## 23. Updated open decisions (supersedes §13)

The list grew. Items #1–#10 are from §13; #11–#22 are new. Numbered so we can resolve them one by one.

1. **Local LLM runtime** for the fast executor — Ollama (default) vs vLLM vs llama.cpp vs MLC. Recommend: **Ollama** for simplicity; revisit if latency is an issue.
2. **Local bus** — Redis (recommended). Alternative: ZMQ.
3. **How Claude is called** — SDK from Python (planner, consolidator, feedback_daemon) vs CLI subprocess. Recommend: **SDK with prompt caching** for daemons; **CLI** for free-form planning sessions.
4. **Fast-loop rate** — 10 Hz / 1 Hz default. Configurable. Confirm.
5. **`obs_bridge` location** — `ros2_ws/src/cloud/obs_bridge/` per the constraint, or relax for this one package and put it in `maurice_bot/`. Recommend: relax for this one.
6. **PR auto-open threshold** — +10pp success rate, n≥20. Tunable.
7. **HF org/namespace** — `innate-inc/skill-<name>` and `innate-inc/orchestrator-<bot>-lora`. Confirm visibility.
8. **Rosbag storage** — B2 → fallback local. Acceptable, or prefer HF LFS / S3?
9. **Reset is a skill or a primitive?** — per-skill `reset.py` (recommended), with shared `_primitives/reset_home.py` for arm-home.
10. **Manual approval gate** — keep training-run approval; harness auto-opens PRs but never auto-merges. Confirm.
11. **Cross-bot transport** — MQTT (recommended) vs Redis-over-Tailscale vs custom WebSocket. MQTT has QoS + last-will; matters when a bot drops.
12. **TTS engine** — Piper (recommended, fast, light) vs Coqui XTTS (better quality, heavier).
13. **STT engine** — Whisper.cpp `base.en` (recommended) vs `small.en`. Trade-off latency vs WER.
14. **Always-on Claude tier** — Haiku triage → Opus escalation (recommended) vs always-Opus. Cost vs latency.
15. **Self-FT cadence** — after every experiment (50 trials)? Or once a week? Recommend: **trigger on N keepers ≥ 500**, not on a wall clock.
16. **Per-skill vs per-bot LoRA adapters** — per-skill is safer (no cross-skill regression). Per-bot is simpler. Recommend **per-skill**.
17. **Worker/watcher turn length** — N=10 trials each before swap (default). Or single-trial alternation. Confirm.
18. **Frame calibration cadence** — every 8 h / on-base-move-5cm (recommended), vs every session, vs on demand only.
19. **Cord-wrap thresholds** — warn 720°, abort 1080° (default). Confirm; depends on Maurice's actual cord length and stiffness.
20. **Peer-divergence policy** — auto-file issue (recommended) vs auto-rollback vs silent. We default to "file and wait for human."
21. **MQTT broker host** — bot-01 (recommended for two-bot dev) vs a third box (cleaner long-term). Tailscale-only either way.
22. **Anatomy spec source** — read URDF from `innate-os/ros2_ws/src/maurice_bot/maurice_description/` (recommended) vs hand-write capsules. URDF gives us joint limits + meshes for free.

---

---

## 33. Open decisions (round 3)

Continuing from §23.

23. **Reflexive loop runs in a thread or a separate process?** Thread is simpler; process is GIL-safe and survives Python heap pauses. Recommend **process** with shared memory for the obs cache (via `multiprocessing.shared_memory`); 100 Hz then survives a GC pause in the executor.
24. **Action chunk horizon.** 500 ms / 5 targets default. Tunable per skill in metadata.json.
25. **Fast-LLM call cancellation.** Anthropic-style HTTP cancellation OR fire-and-forget with a TTL flag? Ollama supports `keep_alive`; we use `httpx.Client().stream(...).iter_bytes(timeout=0.2)` and abandon. Recommend **client-side timeout, abandoned result discarded**.
26. **PlanManager service vs in-process.** Recommend in-process function — no IPC overhead — but expose a Redis API for telemetry (`plan.current`).
27. **Trial-active lock semantics.** A file is fragile to crashes. Recommend a small TTL key in Redis (`lock:trial:<bot>`), `EXPIRE 600`. Combined with a heartbeat from trial_runner. Codex IPC consumer checks this.
28. **Failure label cadence.** Per-trial via Haiku, or batched nightly? Recommend **per-trial Haiku** for ambiguous outcomes (so consolidator pass has clean labels); batched only if cost runs hot.
29. **Episode-cheap promotion buffer size.** 30 s of full-fidelity obs in RAM ≈ 800 MB at 10 Hz. Too big? Cap at 15 s (≈ 400 MB) and accept some loss on long trials. Confirm or compress (JPEG already cheap).
30. **Per-skill vs global fast-LLM adapter?** §17 said per-skill. We could also do **per-skill-family** (manipulation vs locomotion vs comms) — saves swap cost. Confirm.
31. **DPO vs SFT only.** DPO is harder to do well with noisy outcome labels. Recommend **SFT-first** on the top 20% successes; introduce DPO once we have ≥ 500 paired near-miss/success episodes.
32. **Plan amendment rate limits.** Defaults: 2 Hz fast_llm, 1 Hz user. Confirm.
33. **Trace sampling in cheap mode.** 1-in-5 default. Always sample around amendment / narration / outcome events. Confirm.
34. **MQTT QoS for narration.** QoS 1 (at-least-once) for `narration.*`. Duplicates are OK because each NarrationEvent has an ID we dedup on. Confirm.
35. **Codex CLI invocation.** Headless via `codex --print` or via a long-running daemon? Recommend headless one-shot per Maildir message — easier to reason about; matches Claude's pattern.

---

