# 9. Evolutionary workflow & branching rules

### 9.1 Repo layout

`innate-os` repo is the canonical home of skill code and episodes. The harness does git operations against it; it never edits other files.

### 9.2 Branch naming

```
main                                      ← protected; current best skills
skill/<name>/exp-<UTC-compact>            ← experiment branch from harness
skill/<name>/exp-<UTC>/eval-<n>           ← optional sub-branch per eval pass
```

Example: `skill/pick_socks/exp-20260516T201030Z`.

### 9.3 Lifecycle

```
1. Claude proposes exp → harness creates branch off main
2. Harness writes skill edits + new episodes on the branch (commits per trial batch)
3. Submit training run via innate_training_node (manual approval gate kept)
4. New checkpoint downloaded → commit on same branch
5. harness exp eval runs 20 fresh trials → eval.json
6. If eval beats main by THRESHOLD (default +10pp success, ≥ baseline n_eval) → open PR
7. PR description = consolidator's summary.md
8. Human review + merge — or close + branch is reaped after RETENTION days
```

### 9.4 Commit & PR rules

Every commit on an experiment branch must include in its message:

```
[exp:<exp_id> trial:<n>] <subject>

success_rate: 0.62 (50 trials)
baseline:     0.51 (skill/pick_socks/main)
delta:        +11pp
artifacts:
  episodes:   12 new
  checkpoint: act_policy_step_135000.pth
```

PR title format: `[skill:<name>] <exp_id> +Δpp (n=<eval>)`.

The PR agent attaches:
- `summary.md` (consolidator output)
- Link to W&B run
- Link to HF dataset version
- List of `dropped/` episodes (with reasons)

### 9.5 Reaping

`harness evo branch reap` removes branches that:
- have not been touched in `HARNESS_BRANCH_RETENTION_DAYS` (default 14), **and**
- are not the parent of an open PR, **and**
- have no manual `keep` tag.

Run this from a daily cron (suggested) — not auto, but a single command.

### 9.6 Who decides what

| Decision                                   | Agent                | Where it runs        |
| ------------------------------------------ | -------------------- | -------------------- |
| What 50 trials to run                      | Claude (planner)     | host machine         |
| Trial outcome (success vs failure)         | Skill's success_criteria.py (deterministic); Claude (judge) for ambiguous | host (post-trial)    |
| Tick-level action                          | Local LLM (fast)     | Jetson               |
| Edit skill code                            | Claude (consolidator)| host                 |
| Open a PR                                  | PR agent             | host                 |
| Merge a PR                                 | **Human**            | GitHub UI            |
| Create a new agent type                    | Claude + template    | host (via §11)       |

We can later promote some decisions (e.g. auto-merge if delta is large and tests pass), but **manual merge is the Phase 1 default.**

---

