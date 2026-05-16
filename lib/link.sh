#!/usr/bin/env bash
# Symlink shared assets from share/ into each tool's expected path.
# Idempotent and non-destructive. Pass --force to replace existing entries.
set -euo pipefail
# shellcheck source=common.sh
. "$(dirname "$0")/common.sh"

FORCE=""
for arg in "$@"; do
  case "$arg" in
    --force)   FORCE="--force" ;;
    --dry-run) export HARNESS_DRY_RUN=1 ;;
    *) die "unknown arg: $arg (expected --force or --dry-run)" ;;
  esac
done

# Make sure share/ subdirs exist before we point links at them.
ensure_dir "$HARNESS_SHARE/skills"
ensure_dir "$HARNESS_SHARE/agents"

# Mapping: SRC_REL -> DST_ABS. Only link into tools whose home dir exists.
link_pair() {
  local src_rel="$1" dst="$2"
  local home_dir="${3:-}"
  if [ -n "$home_dir" ] && [ ! -d "$home_dir" ]; then
    dim "skip $dst (tool home $home_dir absent)"
    return 0
  fi
  symlink_safe "$HARNESS_SHARE/$src_rel" "$dst" "$FORCE"
}

info "linking shared assets ${HARNESS_DRY_RUN:+(dry-run)}"

# Claude: user-level skills dir is supported at ~/.claude/skills
link_pair skills    "$CLAUDE_HOME/skills"                    "$CLAUDE_HOME"

# Codex: skipped — `~/.codex/skills/` holds `.system/<builtin>/` which we must
# not shadow, and codex's loader probably expects skills flat (not in shared/).
# Hand-link individual skills if desired:  ln -s ~/.learning-harness/share/skills/<name> ~/.codex/skills/<name>

# Openclaw: namespaced sub-dirs so we don't clobber per-install entries.
link_pair skills    "$OPENCLAW_HOME/plugin-skills/shared"    "$OPENCLAW_HOME"
link_pair agents    "$OPENCLAW_HOME/agents/shared"           "$OPENCLAW_HOME"

ok "link pass complete"
