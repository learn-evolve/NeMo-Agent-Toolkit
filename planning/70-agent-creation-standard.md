# 11. Agent creation standard

How Claude makes a new agent for the harness.

### 11.1 Agent manifest (yaml)

```yaml
# ~/.learning-harness/agents/<name>/manifest.yml
name: pick-socks-evaluator
type: evaluator                       # planner|executor|consolidator|evaluator|custom
version: 0.1.0
description: "Run 20 evaluation trials and score the result."
inputs:
  - { name: exp_id,  type: string,  required: true }
  - { name: n,       type: int,     default: 20    }
outputs:
  - { name: success_rate, type: float }
  - { name: report,       type: path  }
required_services:
  - redis
  - innate-os/skills/pick_socks
required_tools:
  - harness loop
  - harness exp eval
model:
  primary:  claude-opus-4-7
  fallback: claude-sonnet-4-6
  reason:   "judging ambiguous failures wants the big model"
budget:
  max_tokens: 200000
  max_minutes: 30
```

### 11.2 Code template

`agents/templates/<type>.py.j2` (Jinja2). Claude fills the placeholders by reading the manifest. Must conform to one of the four type interfaces in `harness_control.agents`.

### 11.3 Registration

Append the agent dir to `agents/registry.yml`. `harness agent list` reads this file; nothing is loaded at import time.

### 11.4 The "create agent" skill

`share/skills/create-agent/SKILL.md` is a SKILL.md that walks Claude through:

1. Ask the user the agent type + name (or take from CLI args).
2. Generate `manifest.yml` from `_manifest.yml.j2`.
3. Generate code from `<type>.py.j2`.
4. Write tests/smoke test.
5. Append to registry.
6. Open a PR in the harness repo.

This is the only standardized path. **No agent is added by hand-written code outside this skill** — keeps the contract enforceable.

---

