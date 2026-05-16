# 15. Risks & how this plan addresses them

| Risk                                                                | Mitigation                                                                                  |
| ------------------------------------------------------------------- | ------------------------------------------------------------------------------------------- |
| Robot does unsafe action because fast LLM hallucinates              | `Action.ttl_ms` + bridge ignores stale/unsafe commands; primitive safety bounds untouched.   |
| Episode log diverges from training pipeline expectations            | We write the existing format (HDF5 with the same keys); added attrs only; covered by tests. |
| Claude rewrites a skill in a way that breaks downstream nodes       | Skill edits land on a branch and go through manual PR; no auto-merge.                       |
| Cloud VLM/VLA latency spikes wreck the fast loop                    | Fast loop never blocks on cloud topics; they are optional inputs with TTL.                  |
| Redis becomes a bottleneck or single point of failure               | Payloads are tiny (no images on the wire); local instance; bridge tolerates broker restart. |
| Branches accumulate / GH gets noisy                                 | `harness evo branch reap` + retention policy; PRs only when threshold met.                  |
| Secrets land in git                                                 | All secrets in `state/secrets/` which is gitignored at harness root; `git ls-files` smoke test on every push. |
| Disk fills with rosbags                                             | Per-trial cap; uploader-or-archive; pruner command for old `runs/<exp_id>/`.                |

---

---

## 21. Updated risks & mitigations (peer-bot, voice, self-FT, cord)

| Risk                                                              | Mitigation                                                                                          |
| ----------------------------------------------------------------- | --------------------------------------------------------------------------------------------------- |
| Bots collide                                                      | Watcher monitors EE distance to peer's volume; abort threshold (~30 cm); shared safety envelope.    |
| Audio feedback loop                                               | Suppress own TTS in own STT for `len(text) * 0.7 s` after emit; speakers physically aimed apart.     |
| Watcher narration arrives too late to matter                      | Narration tagged with worker `seq`; worker only applies if `now - emit_seq < ttl_seqs` (default 10).|
| Self-FT regresses other skills                                    | Per-skill LoRA + small replay buffer of base demos; A/B with rollback (§17.4).                       |
| Reward hacking in self-FT                                         | Success criteria must include world-state checks the executor doesn't control; watcher-validated.    |
| Cord estimator drift                                              | Hard cap on wraps; VLM watcher cross-checks at every untangle event; estimator confidence decays.    |
| Frame calibration stale → bad coordinates                         | Re-cal every 8 h or > 5 cm base motion; narration degrades to "approximate" when stale.              |
| MQTT broker unavailable                                           | Bots fall back to solo mode (skip swarm features); local trials continue.                            |
| Always-on Claude token cost                                       | Haiku triage, Opus only on escalation, per-day token cap, prompt caching enabled.                    |
| File-IPC race / orphan files                                      | Maildir convention (tmp → final rename, processing → done); janitor every hour removes >7-day `.done`.|
| HF push pushes secrets                                            | `git ls-files` smoke-check on every push; pre-push hook scans for known secret patterns.             |

---

