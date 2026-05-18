#!/usr/bin/env bash
# reset — dispatcher to the reset skill (auto-discovered).
set -euo pipefail
SKILLS_ROOT="${HARNESS_SKILLS_ROOT:-$HOME/skills}"
SKILL="$SKILLS_ROOT/reset/skill.py"
[ -f "$SKILL" ] || { echo "reset: $SKILL missing (run 'harness skills pull')" >&2; exit 1; }
exec python3 "$SKILL" "$@"
