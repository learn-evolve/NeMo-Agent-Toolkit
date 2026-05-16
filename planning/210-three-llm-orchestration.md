# 29. Three-LLM orchestration — Claude, Codex, Ollama

A clear division. The single rule:

> **Each model has a domain. They communicate by writing to channels and files. None of them is a control-plane peer of another during a live trial.**

### 29.1 Domain matrix

| Job                              | Owner            | Why this owner                                              |
| -------------------------------- | ---------------- | ----------------------------------------------------------- |
| Per-tick action chunk            | **Ollama**       | Must be fast; small context; predictable.                   |
| Per-tick watcher narration       | **Ollama**       | Same.                                                       |
| Plan generation (pre-trial)      | **Claude**       | Reasoning, schema fluency, judgment.                        |
| Plan amendment (live)            | **Ollama**       | Latency.                                                    |
| Consolidation (post-trial)       | **Claude**       | Long-context reasoning across many traces.                  |
| Skill code edits                 | **Codex**        | Code generation + can run tests; CLI is the right tool.     |
| PR descriptions / branch policy  | **Claude**       | Writing + judgment.                                         |
| User-feedback interpretation     | **Claude (Haiku) → Opus** | Conversational warmth, escalation on hard cases.     |
| LoRA dataset prep                | **Codex**        | Data wrangling code.                                        |
| Failure triage / labeling        | **Claude (Haiku)**| Cheap classification at scale.                              |
| Agent template creation          | **Claude (via skill)**| §11.4 already.                                          |

### 29.2 Live-trial isolation

During a trial, **only the fast LLM is in the loop**. Claude and Codex are explicitly off-path:

- Claude may have produced the plan; once the trial starts, Claude is not consulted.
- Codex cannot modify any file the running trial reads.
- A `state/trial_active.lock` file blocks Codex's IPC inbox processing of any "edit skills/<current>" message until the trial completes.

Mid-trial Claude calls are restricted to:
- the always-on feedback daemon (Haiku) reacting to a user voice command, which writes a `user_directive` to the bus — and even those are bounded (§18.3) and never directly issue actions.

### 29.3 Handoff patterns (file IPC)

The three pre-defined message kinds across `~/.learning-harness/ipc/`:

#### 29.3.1 Claude → Codex: `apply_patch`

```jsonc
{
  "id": "01JC...",
  "from": "claude",
  "to":   "codex",
  "kind": "apply_patch",
  "ts":   "...",
  "body": {
    "exp_id":    "exp-…",
    "skill":     "pick_socks",
    "branch":    "skill/pick_socks/exp-…",
    "rationale_md": "runs/exp-…/proposal.md",
    "patch":     "runs/exp-…/proposal.diff",            // unified diff
    "tests":     ["pytest -q skills/pick_socks/tests/"],
    "ack_channel": "claude"
  }
}
```

Codex applies, runs tests, writes outcome to `ipc/claude/inbox/<id>-apply_patch-result.json`.

#### 29.3.2 Codex → Claude: `patch_result`

```jsonc
{
  "id":   "01JC...-result",
  "from": "codex", "to": "claude",
  "kind": "patch_result",
  "body": {
    "ref":         "01JC...",
    "applied":     true,
    "commit_sha":  "abc1234",
    "tests_passed":true,
    "test_log":    "ipc/codex/archive/01JC-tests.log",
    "files_touched": ["skills/pick_socks/skill.py","skills/pick_socks/metadata.json"]
  }
}
```

#### 29.3.3 Harness → Claude: `consolidate_request`

```jsonc
{
  "id": "...",
  "from": "harness",
  "to":   "claude",
  "kind": "consolidate_request",
  "body": {
    "exp_id":      "exp-…",
    "skill":       "pick_socks",
    "dossier_dir": "runs/exp-…",
    "n_trials":    50,
    "out_dir":     "runs/exp-…/consolidation/"
  }
}
```

Claude writes back `consolidate_result` with `proposal.md`, `proposal.diff`, `summary.md`, and optionally an `apply_patch` to `codex/inbox` directly (chained handoff).

### 29.4 Why files for Claude↔Codex

- **Auditable.** `ls ipc/*/archive/` shows every interaction.
- **Re-playable.** A bug investigation can replay the exact sequence.
- **Survivable.** Either daemon can restart mid-handoff without losing state.
- **Schemed.** JSON-Schema validates every message; no ad-hoc text.
- **Manual injection.** Drop a file by hand to force a step.

### 29.5 Non-interference rules (the bright lines)

1. **Ollama never writes to `~/.learning-harness/`** (except `runs/<id>/llm_traces/`). It can't write skill code, can't open PRs.
2. **Claude never writes to `ipc/harness/` to run shell commands.** It proposes; Codex executes.
3. **Codex never edits `~/.learning-harness/control/` or `lib/`.** Codex can only touch innate-os files matched against `skill_paths` allowlist.
4. **Trial-active lock.** While `state/trial_active.lock` exists, no IPC consumer touches that trial's skill files.

These rules are enforced by the IPC dispatcher, not by goodwill.

---

