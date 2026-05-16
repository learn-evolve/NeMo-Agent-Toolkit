# 17. Self-fine-tuning the fast executor

Yes — the orchestrator LLM can fine-tune itself on its own good episodes. It's a small LoRA adapter trained off-Jetson, hot-swapped in.

### 17.1 Why this is feasible

- Fast executor is a 3B-class model; LoRA adapters are ~50 MB.
- Each trial produces ~300 `(obs, decision)` traces at 10 Hz over 30 s.
- 50 trials × ~50% success rate ≈ 7500 positive (state→action) samples per experiment — plenty for a LoRA pass.
- Training off-Jetson is cheap (consumer GPU); hot-swap is one Ollama `cp` + restart.

### 17.2 Data flow

```
1. Episode runs. Executor logs each tick:
   (prompt_excerpt, plan_snapshot, action_emitted, was_replan_hint?) → traces/<trial>.jsonl
2. After trial: trial outcome attached → labeled.jsonl
3. After consolidation: keepers list → train/<exp_id>.jsonl
4. Builder converts to one of two formats:
   • SFT: (prompt → gold_action) from successful keepers only
   • DPO: (prompt → success_action, failure_action) from paired traces
5. Upload to training orchestrator → LoRA fine-tune of base model
6. Resulting adapter file → HF model repo (innate-inc/orchestrator-<bot>-lora)
7. Jetson pulls adapter, Ollama Modelfile updated:
       FROM qwen2.5:3b
       ADAPTER ./exp-<id>.gguf
8. Hot-swap: `ollama create orch-v<n> -f Modelfile`
9. A/B promotion (§17.4) decides whether to use it.
```

### 17.3 New components

| New file                                                | Where               | What                                                              |
| ------------------------------------------------------- | ------------------- | ----------------------------------------------------------------- |
| `control/harness_control/sft_builder.py`                | harness             | Converts trace + outcome → SFT/DPO jsonl                          |
| `control/harness_control/adapter_swap.py`               | harness             | Talks to local Ollama: build, list, swap, gc                      |
| `evolution/harness_evolution/lora_promote.py`           | harness             | A/B promotion loop (§17.4)                                        |
| `ros2_ws/src/cloud/innate_training_node/finetune.py`    | innate-os (additive)| New mode "lora-orchestrator" for the existing service             |
| `innate-os/skills/_template/uses_orchestrator.json`     | innate-os           | Skill flag: does this skill use the orchestrator LLM at all       |

### 17.4 A/B promotion

A new adapter is **never** promoted automatically. After build:

1. Mark it `candidate-v<n>`.
2. Run 20 eval trials, model A (current prod) vs model B (candidate) interleaved.
3. Compute success-rate delta + win-rate per trial.
4. Promote if `delta ≥ +5pp` and `n ≥ 20` and `lower_ci_95 > 0`. Else discard.
5. Always keep last 3 versions on disk for instant rollback (`adapter_swap.py rollback`).

### 17.5 Risks specific to self-FT

- **Reward hacking** — the executor learns to *appear* successful by emitting actions that satisfy our success criteria but aren't useful. Mitigation: success criteria includes both robot state AND scene state (which the executor doesn't directly control); watcher-validated success required for keepers.
- **Catastrophic forgetting on other skills.** Mitigation: per-skill adapters (Modelfile per skill), or a small replay buffer of mixed-skill data in every fine-tune.
- **Distribution shift after enough self-FT iterations.** Mitigation: every Nth iteration includes some demonstrations from base (human teleop or original ACT rollouts).

---

