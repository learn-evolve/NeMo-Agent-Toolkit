# 19. File-IPC for codex / claude / harness coordination

Per your direction: codex and the claude CLI talk via files. The harness uses the same convention so anything (cron, a remote shell, a notebook) can drop a message.

### 19.1 Layout

```
~/.learning-harness/ipc/
├── feedback/
│   ├── inbox/                # user → feedback_daemon
│   └── archive/
├── claude/
│   ├── inbox/                # any → claude (CLI sessions tail this)
│   ├── outbox/               # claude → any
│   └── archive/
├── codex/
│   ├── inbox/                # claude (or harness) → codex for execution
│   ├── outbox/               # codex's results
│   └── archive/
├── harness/
│   ├── inbox/                # any → harness CLI runner
│   └── archive/
└── README.md
```

### 19.2 Message format

One JSON file per message. Maildir-style atomic write (`<ulid>.tmp` → rename to `<ulid>.json`). Consumer renames to `.processing`, then to `.done` or `.failed`. No locks. ULID gives ordering.

```jsonc
{
  "id": "01JC...",
  "from": "feedback_daemon",
  "to":   "codex",
  "kind": "execute",
  "ts":   "2026-05-16T20:30:11Z",
  "body": {
    "task": "open a PR with the consolidator diff at runs/exp-…/proposal.diff",
    "context_files": ["runs/exp-…/proposal.diff", "runs/exp-…/summary.md"],
    "reply_to": "claude"
  }
}
```

### 19.3 Which agent does what

| Agent       | Reads inbox              | Writes outbox to     | Typical job                                 |
| ----------- | ------------------------ | -------------------- | ------------------------------------------- |
| claude CLI  | `claude/inbox/`          | `codex/inbox/` or `harness/inbox/` | consolidate, propose, plan-edit  |
| codex CLI   | `codex/inbox/`           | `claude/inbox/`      | run commands, write skill code, run tests   |
| harness     | `harness/inbox/`         | any                  | structured operations (sync, eval, push)    |
| feedback_d. | `feedback/inbox/` + voice | `claude/inbox/`     | enqueue user directive for claude review    |

A simple `harness ipc tail` shows the live stream of messages across all dirs.

### 19.4 Why files over a service

- Survives daemon restarts; nothing is lost.
- Trivially auditable (`ls ipc/*/archive/ | wc -l`).
- A human can manually drop a file to inject input.
- No protocol versioning across processes — just JSON.

---

