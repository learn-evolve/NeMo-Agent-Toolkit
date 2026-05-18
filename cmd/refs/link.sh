#!/usr/bin/env bash
# Symlink ~/skills and ~/agents into each tool's expected path.
# Idempotent and non-destructive. Pass --force to replace existing entries.
#
# Per CLAUDE.md the harness ships no skill or agent content of its own.
# Skills live at ${HARNESS_SKILLS_ROOT:-$HOME/skills} (git repo) and
# agents at ${HARNESS_AGENTS_ROOT:-$HOME/agents}. This script exposes
# those roots to ~/.claude/skills and ~/.openclaw/plugin-skills/shared
# so tools can discover them without duplicate trees.
set -euo pipefail
# shellcheck source=../../shlib/common.sh
. "$(dirname "$0")/../../shlib/common.sh"

FORCE=""
for arg in "$@"; do
  case "$arg" in
    --force)   FORCE="--force" ;;
    --dry-run) export HARNESS_DRY_RUN=1 ;;
    *) die "unknown arg: $arg (expected --force or --dry-run)" ;;
  esac
done

link_pair() {
  # SRC_ABS -> DST_ABS, but only if the tool's home dir is present.
  local src="$1" dst="$2" home_dir="${3:-}"
  if [ -n "$home_dir" ] && [ ! -d "$home_dir" ]; then
    dim "skip $dst (tool home $home_dir absent)"
    return 0
  fi
  if [ ! -d "$src" ]; then
    warn "skip $dst (source $src absent — run 'harness skills pull' first?)"
    return 0
  fi
  symlink_safe "$src" "$dst" "$FORCE"
}

info "linking ~/skills + ~/agents into tools ${HARNESS_DRY_RUN:+(dry-run)}"

# Claude: surface the whole skills + agents roots at ~/.claude/{skills,agents}.
link_pair "$HARNESS_SKILLS_ROOT" "$CLAUDE_HOME/skills"                  "$CLAUDE_HOME"
link_pair "$HARNESS_AGENTS_ROOT" "$CLAUDE_HOME/agents"                  "$CLAUDE_HOME"

# Openclaw: namespaced sub-dirs so the symlink doesn't clobber per-install entries.
link_pair "$HARNESS_SKILLS_ROOT" "$OPENCLAW_HOME/plugin-skills/shared"  "$OPENCLAW_HOME"
link_pair "$HARNESS_AGENTS_ROOT" "$OPENCLAW_HOME/agents/shared"         "$OPENCLAW_HOME"

ok "link pass complete"
