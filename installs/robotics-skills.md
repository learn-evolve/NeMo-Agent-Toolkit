# Robotics skill pack

A curated set of external Claude skills useful for the Maurice / Innate-OS stack: ROS 2 development, planning, perception, manipulation, and agentic control. Each skill is a `SKILL.md`-bearing repo that gets cloned under `share/skills/<name>/` and is then symlinked into every CLI tool by `harness link`.

> **Repo URLs below are sourced from a user-provided list. The repos themselves exist on GitHub, but the per-repo *contents/quality* descriptions reflect the source's claims — confirm by reading each repo's README before relying on it.**

## Sources

### Official / scaffolding

| Name | Repo | Purpose |
| ---- | ---- | ------- |
| `anthropic-skills` | https://github.com/anthropics/skills | Official Anthropic skill collection. Includes `skill-creator` (scaffolds new `SKILL.md` packages) and the document suite (pdf/word/excel/pptx). Install first — it sets the standard. |

### Robotics-specific

| Name | Repo | Purpose |
| ---- | ---- | ------- |
| `robotics-agent-skills` (arpitg) | https://github.com/arpitg1304/robotics-agent-skills | ROS 1/ROS 2 patterns, MoveIt2 manipulation, grasp planning, force/torque, SOLID, testing. |
| `robotics-agent-skills` (vicky) | https://github.com/vicky23383/robotics-agent-skills | Anthropic-format robotics dev skills (alternate curation). |
| `ros2-engineering-skills` | https://github.com/dbwls99706/ros2-engineering-skills | Production ROS 2: Nav2, MoveIt 2, deployment patterns. |
| `ros2-claude-code-template` | https://github.com/harunkurtdev/ros2-claude-code-template | Template/skill set for ROS 2 architecture, nodes, messaging, best practices. |

### General-purpose curations (browse, cherry-pick)

| Name | Repo | Purpose |
| ---- | ---- | ------- |
| `awesome-claude-skills` (composio) | https://github.com/ComposioHQ/awesome-claude-skills | ~1000+ skills index. Search for "ros", "robot", "nav", "vision". |
| `awesome-claude-skills` (travisvn) | https://github.com/travisvn/awesome-claude-skills | Alternate index of skills + resources. |
| `claude-skills` (alirezarezvani) | https://github.com/alirezarezvani/claude-skills | 260+ production-ready skills (mostly engineering; some adaptable). |

### Not a skill (FYI)

- **Open Evolve** — open-source AI agent / evolutionary framework, not a `SKILL.md`-format Claude Skill. Don't try to install it via this recipe. If you want evolutionary loops, consume it from `~/.learning-harness/planning/50-evolution-workflow.md` instead.

## Install target

The harness convention:

```
share/skills/<name>/SKILL.md           # source of truth, you commit this
~/.claude/skills/<name>                 # symlinked here by `harness link`
~/.openclaw/plugin-skills/shared/<name> # symlinked here too
```

So `git clone` lands under `share/skills/`, then `harness link` does the rest.

When a repo contains *multiple* skills (e.g. `anthropics/skills` has many), clone the whole repo into `share/skills/<repo-name>/` and either (a) trust the subdirectory layout (Claude reads nested `SKILL.md` files), or (b) symlink the individual sub-skills into `share/skills/` flat — your call.

## Recommended order

For a ROS 2 mobile manipulator like Maurice:

1. **`anthropics/skills`** — official baseline, gives `skill-creator` and standard formats.
2. **`arpitg1304/robotics-agent-skills`** — broadest ROS/MoveIt base.
3. **`dbwls99706/ros2-engineering-skills`** — production ROS 2 specifics (Nav2 / MoveIt 2).
4. **`harunkurtdev/ros2-claude-code-template`** — template/architectural patterns.
5. **`vicky23383/robotics-agent-skills`** — supplements arpitg's set; install if non-overlapping.
6. **Browse `ComposioHQ/awesome-claude-skills`** for: planning, web-use, frontend/dashboard, hierarchical-planning ("superpowers"-style). Cherry-pick rather than bulk-install.
7. **Browse `alirezarezvani/claude-skills`** for adaptable engineering skills (testing, docs, refactor).

## Prompt for Claude Code

Run from the harness root (`cd ~/.learning-harness`). Paste into Claude Code:

```
You are working in ~/.learning-harness. The harness uses share/skills/<name>/
as the source-of-truth location for skills; `harness link` then symlinks each
into ~/.claude/skills/ and ~/.openclaw/plugin-skills/shared/.

Read installs/robotics-skills.md for the full recipe and URLs. Then:

1. For each repo in the "Recommended order" list, verify it exists with
   `git ls-remote <url> HEAD`. If unreachable, mark SKIPPED and continue.
2. Clone confirmed repos into share/skills/<repo-name>/ (use the repo's own
   name, kebab-cased). Skip if already present (idempotent).
3. For each cloned repo, read its top-level README and any SKILL.md it
   contains. Report in 1–2 sentences what the repo actually delivers, so I
   can sanity-check it against the recipe's description.
4. After all clones, run `~/.learning-harness/bin/harness link` to wire them
   into ~/.claude/skills.
5. Run `~/.learning-harness/bin/harness status` and report what's installed.

For the two "awesome-*" curation repos (ComposioHQ, travisvn), do NOT clone
the whole thing — they're indexes. Instead, grep their README for robotics
keywords ("ros", "nav", "moveit", "robot", "planning", "vision") and report
the top 10 candidates with their links. I'll pick which to actually install.

Stop and ask before installing anything that: has had no commits in >12
months, exceeds 100 MB on disk, or pulls heavy runtime deps (CUDA wheels,
ros packages, conda envs). Report what you did and what you skipped at the
end.
```

## Custom skill outline: face-rec + nav integration

If you want a Maurice-specific skill that combines face recognition with navigation (e.g. "find Alice and follow her"), scaffold one under `share/skills/face-follow/`:

```
share/skills/face-follow/
  SKILL.md          # name, description, inputs, when-to-invoke
  prompts/          # how Claude should reason about the goal
  examples/         # 2–3 worked traces (intent → ROS actions)
  scripts/          # optional deterministic entrypoint
```

Minimum `SKILL.md` body:

- **When to use**: user asks the robot to find / follow / greet a specific person by name.
- **Inputs**: target person identifier (string); optional time budget.
- **Behavior**: subscribe to the main camera, run face embedding against the known-faces registry, on match emit a `nav_to_pose` skill request toward that person's last-known frame, then `follow_person` until cancel.
- **Failure modes**: no match in N seconds → speak "I can't find <name>"; multiple matches → ask for disambiguation; lost track → re-acquire from last bearing.
- **Cloud vs local**: the recognition step should prefer a local embedder and only fall back to `proxy-v1.innate.bot` if no local model is available.

Use `skill-creator` (from `anthropics/skills`) to expand this outline into a real `SKILL.md`.

## Notes

- The harness deliberately does **not** auto-clone — threat model is "someone hands you a list of plausible-sounding repos." Always verify and read before pulling.
- If you decide auto-install is worth it, the natural extension is `state/skills.conf` (parallel to `refs.conf`) plus a `harness skills sync` subcommand that clones into `share/skills/<name>/`. See the open question in `installs/README.md`.
