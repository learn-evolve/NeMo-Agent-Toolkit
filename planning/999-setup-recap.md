# 41. Setup file map (recap)

After this conversation, `~/.learning-harness/` contains:

| Path                            | Purpose                                                 |
| ------------------------------- | ------------------------------------------------------- |
| `.env.example`                  | Template — every knob documented                        |
| `.env`                          | Local config (gitignored)                               |
| `.gitignore`                    | secrets, runs, ipc, mounts                              |
| `env.sh`                        | sourced by ~/.zshrc — wires PATH and loads `.env`       |
| `bin/harness`                   | CLI dispatcher                                          |
| `lib/`                          | bootstrap (installers, refs, mounts, shell)             |
| `state/secrets/`                | API keys, tokens (gitignored)                           |
| `state/refs.conf`               | innate-docs (and future)                                |
| `state/mounts.conf`             | innate-os                                               |
| `runs/`                         | per-experiment outputs (gitignored)                     |
| `innate-os` → `~/innate-os`     | symlink to your robot OS                                |
| `innate-docs/`                  | managed VCS reference                                   |
| `planning.md`                   | this document                                           |

To start work on Phase 1 from a clean shell:

```sh
source ~/.zshrc                        # picks up env.sh → loads .env
harness status                         # confirms tools, refs, mounts, links
harness refs sync                      # innate-docs at tip
harness mounts link                    # innate-os mounted
# secrets if needed:
echo "$ANTHROPIC_API_KEY" > ~/.learning-harness/state/secrets/anthropic.txt
echo "$HF_TOKEN"          > ~/.learning-harness/state/secrets/hf.txt
```

Now we can write the Spine (§24.1) and spawn the 10 agents.

---

End of plan. Critical paths unchanged: **Spine → Agent 1,2,3 → Agent 9 → Agent 5 → Agent 4/6 → Agent 10 → Phase 2**. New §37 makes the strategic tier preemptable; §38 makes failure-and-retry the default behavior (the skill is the loop); §39 makes episode and SFT data flow to HF cleanly; §40 turns "we don't care about safety" into a named preset, not a free-for-all.


