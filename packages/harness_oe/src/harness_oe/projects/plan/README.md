# plan — BT-orchestration plan-evolution project

Evolves `initial_program.md` (the seed plan for behavior-tree orchestration)
using `evaluator.py` (rubric scorer) and the local LLM-backed compatible
shim.

## Quick start

```sh
# 1. start the OpenAI-compatible LLM shim
harness llm-shim up

# 2. run one short evolution (auto-starts the shim if it's down)
harness oe run plan --iterations 3

# 3. see what came out
ls ~/.learning-harness/runs/oe/plan/

# 4. stop the shim when done
harness llm-shim down
```

## Layout

- `initial_program.md` — seed plan document (edited by the model each iteration).
- `evaluator.py` — `evaluate(path) -> dict[str, float]`; `combined_score` is
  the mean of the rubric dimensions. Hard zero if a forbidden name (e.g. the
  Bluetooth `maurice_bt_provisioner`) is reused for the BT package.
- `config.yaml` — pointed at `http://127.0.0.1:11435/v1` (the LLM shim).

## Rubric

| dimension     | what it checks                                                    |
| ------------- | ----------------------------------------------------------------- |
| sections      | required headings present (Goal, Architecture, Milestones, …)     |
| files         | real on-disk paths (`behavior-tree-runner`, `bt.schema.json`, `evt.log`, …)  |
| concepts      | orchestrator/sub-skill/retry/voice/BehaviorTree.CPP/etc.          |
| length        | 1500..5000 words (triangular)                                     |
| milestones    | ≥3 enumerated milestones under a Milestones heading               |
| code_blocks   | ≥1 fenced code block (rewarded extra for ≥2)                      |
| no_forbidden_names | hard 0 if `maurice_bt_provisioner` (BLE) reused as a BT name |
