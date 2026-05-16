# installs/

Recipes for things that get pulled *into* the harness but aren't core tooling.

Distinct from the sibling concepts:

| Concept | Where | What it does |
| ------- | ----- | ------------ |
| **CLI installers** | `lib/install-{claude,codex,openclaw}.sh` | Install the three CLI runtimes themselves. |
| **VCS refs** | `state/refs.conf` | Force-synced read-only checkouts (e.g. `innate-docs`). |
| **Local mounts** | `state/mounts.conf` | Symlinks to working trees you own (e.g. `innate-os`). |
| **Skill packs** *(this dir)* | `installs/*.md` | Curated lists of external skills/agents to clone into `share/skills/` (and thus into every tool). |

Each file here is a **recipe**: a markdown document with sources, install steps, and a copy-pasteable prompt for Claude Code to actually do the work. Recipes are intentionally *not* auto-executed — you read them, decide what you want, and run the prompt.

## Convention for a recipe

1. **Source list** — name, URL, one-line purpose. Mark unverified URLs as `(verify)`.
2. **Install target** — typically `share/skills/<name>/` (gets symlinked into `~/.claude/skills/<name>` by `harness link`).
3. **Claude prompt** — fenced block, ready to paste, that tells Claude how to clone + verify + report.
4. **Notes** — config tips, ordering, known incompatibilities.

## Current recipes

- [robotics-skills.md](robotics-skills.md) — ROS 2 / planning / perception skill pack for the Maurice stack.
