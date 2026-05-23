# agent_skills/

Markdown skill files consumed by coding agents (Cursor, Claude Code,
Codex) when working on this repo. Modeled on NAT's `skills/`
directory but renamed to avoid colliding with the runtime
`/home/jetson1/skills/` tree.

Each skill is a single `SKILL.md` with frontmatter:

```yaml
---
name: <kebab-case>
description: <one-line description>
applies_to: <glob or path list>
---
```

| Skill | Purpose |
|-------|---------|
| `harness-workflow-creation/` | How to add a NAT workflow under `packages/harness_workflows/` |
| `harness-bt-monitoring/`     | How `bt_observer` derives state from `evt.*` |
| `harness-rewriter-authoring/`| Conventions for `experiment_rewriter` sub-agents |
| `harness-skill-evolution/`   | Lifecycle of a skill rewrite from proposal to promotion |
