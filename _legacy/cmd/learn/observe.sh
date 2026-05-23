#!/usr/bin/env bash
# observe — dispatcher to the observe skill (auto-discovered).
set -euo pipefail
SKILLS_ROOT="${HARNESS_SKILLS_ROOT:-$HOME/skills}"
SKILL="$SKILLS_ROOT/observe/skill.py"
[ -f "$SKILL" ] || { echo "observe: $SKILL missing (run 'harness skills pull')" >&2; exit 1; }
exec python3 "$SKILL" "$@"
