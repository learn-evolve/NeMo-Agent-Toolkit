# Planning Documentation

This directory used to be a single monolithic `planning.md` (~3400 lines). It was split into one file per topical cluster for navigability; content is preserved verbatim from the original. The top-level `planning.md` is now a short pointer to this index.

| File | Topic | One-sentence summary |
| ---- | ----- | -------------------- |
| [00-goal-and-architecture.md](00-goal-and-architecture.md) | Goal, existing pieces, conceptual architecture, loop timing & data flow | Why the harness exists, what it plugs into, the three-tier model, and the three concentric loops. |
| [10-transport.md](10-transport.md) | Transport — Redis pub-sub & topic catalog | Why Redis, default endpoint, channel catalog (obs/act/ctl/evt), images-by-reference via shm. |
| [20-harness-changes.md](20-harness-changes.md) | Phase 1 — `~/.learning-harness` changes | Directory layout, new CLI surface, Python deps, what is stubbed vs real in Phase 1. |
| [30-innate-os-changes.md](30-innate-os-changes.md) | Phase 2 — `~/innate-os` changes | Additive changes to `agents/`, `skills/`, and `ros2_ws/src/cloud/` — bridge, msgs, VLM/VLA/Pose. |
| [40-schemas.md](40-schemas.md) | Schemas (Observation, Action, Plan, Trial, Episode, LogEntry) | Pydantic-backed JSON contracts for everything that crosses a process boundary. |
| [50-evolution-workflow.md](50-evolution-workflow.md) | Evolutionary workflow & branching rules | Repo layout, branch naming, lifecycle, commit/PR conventions, reaping, decision ownership. |
| [60-external-publishing.md](60-external-publishing.md) | External publishing (W&B / HF / rosbags) | One run per experiment batch, HF dataset + model repos, B2/S3/HF LFS rosbag storage, sqlite ledger. |
| [70-agent-creation-standard.md](70-agent-creation-standard.md) | Agent creation standard | Manifest yaml, code template, registry, the `create-agent` SKILL.md that Claude follows. |
| [80-cloud-refactor.md](80-cloud-refactor.md) | Cloud refactor — VLM / VLA / FoundationPose | Why these live in `ros2_ws/src/cloud/`, the common pattern, endpoint policy, latency budget. |
| [90-decisions.md](90-decisions.md) | Open decisions (rounds 1, 2, 3) | Three accumulated rounds of confirm-or-pick decisions: runtime, transport, models, thresholds. |
| [100-build-plan.md](100-build-plan.md) | Build plan (M1–M14, stages A–I, 10-agent matrix) | Original milestones, the multi-stage plan that supersedes them, and the parallel build matrix. |
| [110-risks.md](110-risks.md) | Risks & mitigations | Failure modes for the base plan and the peer-bot/voice/self-FT/cord additions. |
| [120-peer-bot.md](120-peer-bot.md) | Bot-to-bot peer learning | Worker/watcher roles, swarm bus over MQTT, frame calibration, narration, shared-skill propagation. |
| [130-self-fine-tune.md](130-self-fine-tune.md) | Self-fine-tuning the fast executor | LoRA pipeline, A/B promotion, per-skill adapters, reward-hacking and forgetting mitigations. |
| [140-voice-feedback.md](140-voice-feedback.md) | Voice + always-on Claude | TTS/STT stack, the feedback daemon, and the Claude `/loop` / `Monitor` / `schedule` patterns. |
| [150-file-ipc.md](150-file-ipc.md) | File-IPC for codex / claude / harness | Maildir layout under `ipc/`, JSON message format, agent inbox/outbox conventions. |
| [160-anatomy-cord.md](160-anatomy-cord.md) | Anatomy-aware live-sweep & cord awareness | Safety envelope, exploration modes, cord-state estimator, `live_sweep` primitive, untangle skill. |
| [170-narration-protocol.md](170-narration-protocol.md) | Peer narration protocol | Three streams (text/numeric/intent), NarrationEvent schema, urgency tiers, references, turn handover. |
| [180-local-llm-template.md](180-local-llm-template.md) | Local-LLM action template | Residual-action standard: worker prompt, action-chunk variant, watcher prompt, SFT pairing. |
| [190-realtime-tiers.md](190-realtime-tiers.md) | Real-time tiers — the 10 ms reality | Reflexive (<10 ms code) / tactical (Ollama) / strategic (Claude); chunk-based control + degradation. |
| [200-plans-versioned.md](200-plans-versioned.md) | Plans as first-class versioned artifacts | PlanVersion schema, amendment flow, history, post-trial re-eval, ownership rules. |
| [210-three-llm-orchestration.md](210-three-llm-orchestration.md) | Three-LLM orchestration — Claude, Codex, Ollama | Domain matrix, live-trial isolation, file-IPC handoff patterns, non-interference bright lines. |
| [220-failure-first-learning.md](220-failure-first-learning.md) | Failure-dominated learning | Failure taxonomy, near-miss detection, DPO pairing, episode-cheap mode, exploration mix. |
| [230-episode-annotations.md](230-episode-annotations.md) | Episode annotations & session state | Sidecar files per trial, fast-LLM annotations, mid-trial write permissions, session.json. |
| [240-logging-v2.md](240-logging-v2.md) | Logging templates v2 | Event-name conventions, action-tick + LLM-trace schemas, tiered retention, the fixed-slots rule. |
| [250-interrupts.md](250-interrupts.md) | Interrupts — the authority model | Authority ladder (0–9), exit modes (H/R/S/A), deceleration profiles, atomic segments, resume policy. |
| [260-streaming.md](260-streaming.md) | Streaming + adaptive planning at low latency | Streaming Claude + Ollama, grammar-constrained decoding, cancel-and-resume, pipelined planning. |
| [270-closed-loop-skills.md](270-closed-loop-skills.md) | Closed-loop skills — retry by default | Skill ABC, canonical grasp example, thin trial runner, RetryPolicy, three retry tiers, refinement. |
| [280-hf-schema.md](280-hf-schema.md) | Hugging Face dataset & model schema | Per-skill episodes + SFT repos, per-bot LoRA repos, push policy, local staging, training consumption. |
| [290-safety-presets.md](290-safety-presets.md) | Safety policy presets | `minimal` (default), `moderate`, `strict`; preset-aware interrupt levels; the "let it fail" knob. |
| [300-rule-of-the-room.md](300-rule-of-the-room.md) | The rule of the room (v2) | The one-paragraph manifesto: tiers, versioned plans, failures-as-data, voice as redundant abort. |
| [999-setup-recap.md](999-setup-recap.md) | Setup file map (recap) | The final layout of `~/.learning-harness/` and the steps to start Phase 1 from a clean shell. |

## Critical path

- [00-goal-and-architecture.md](00-goal-and-architecture.md) — start here; sets the three-tier model and the loop diagram.
- [10-transport.md](10-transport.md) — the Redis contract every other piece depends on.
- [40-schemas.md](40-schemas.md) — the data models that cross every boundary.
- [100-build-plan.md](100-build-plan.md) — the multi-stage plan + the 10-agent parallel build matrix.
- [300-rule-of-the-room.md](300-rule-of-the-room.md) — the one paragraph to put at the top of every agent's system prompt.
- [250-interrupts.md](250-interrupts.md) — the safety-critical authority model that governs every abort/preempt path.
