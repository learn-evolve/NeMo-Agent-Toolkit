# bt_skill_planner

OE seed for behavior-tree and skill composition planning. It is intentionally
modular: the best candidate should use existing `/home/jetson1/skills` and
`/home/jetson1/agents` first, then propose small reusable missing skills only
when a gap is real.

Run:

```bash
uv run harness oe run bt_skill_planner --iterations 4
```
