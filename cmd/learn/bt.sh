#!/usr/bin/env bash
# bt — dispatcher for the behavior-tree-runner skill (behavior trees).
#
# The skill lives at $HARNESS_SKILLS_ROOT/behavior-tree-runner/skill.py
# (default: ~/skills/behavior-tree-runner/skill.py). Per AGENTS.md the harness
# itself ships no skill content — this is a thin dispatcher.
set -euo pipefail

ROOT="${HARNESS_ROOT:-$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../.." && pwd)}"
SKILLS_ROOT="${HARNESS_SKILLS_ROOT:-$HOME/skills}"
export HARNESS_ROOT HARNESS_SKILLS_ROOT="$SKILLS_ROOT"

SKILL="$SKILLS_ROOT/behavior-tree-runner/skill.py"

if [ ! -f "$SKILL" ]; then
  echo "bt: behavior-tree-runner skill missing at $SKILL" >&2
  echo "    run 'harness skills pull' to clone the skills repo." >&2
  exit 1
fi

sub="${1:-help}"; shift || true

case "$sub" in
  validate)   exec python3 "$SKILL" validate-tree "$@" ;;
  run)        exec python3 "$SKILL" run-tree      "$@" ;;
  apply-patch) exec python3 "$SKILL" apply-patch  "$@" ;;
  respond)    exec python3 "$SKILL" respond       "$@" ;;
  help|-h|--help|"")
    cat <<EOF
harness bt — behavior tree dispatcher (behavior-tree-runner skill)

usage:
  harness bt validate    <tree.json>
  harness bt run         <tree.json> [--max-ticks N] [--tick-hz HZ] [--trace]
  harness bt apply-patch <tree.json> <patch.json> [--out <file>]
  harness bt respond     [--once] [--model <name>]

skill lives at: $SKILL
schema:         $ROOT/contracts/bt.schema.json
EOF
    [ "$sub" = help ] || [ "$sub" = "" ] || [ "$sub" = "-h" ] || [ "$sub" = "--help" ] && exit 0 || exit 2
    ;;
  *)
    echo "bt: unknown sub: $sub" >&2; exit 2 ;;
esac
