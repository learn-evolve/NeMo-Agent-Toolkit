#!/usr/bin/env bash
# plan — dispatcher to planner skill/agent (auto-discovered).
#   harness plan online   → ~/skills/online-planner
#   harness plan offline  → ~/agents/high-planner
set -euo pipefail
SKILLS_ROOT="${HARNESS_SKILLS_ROOT:-$HOME/skills}"
AGENTS_ROOT="${HARNESS_AGENTS_ROOT:-$HOME/agents}"

mode="${1:-help}"; shift || true
case "$mode" in
  online)
    SKILL="$SKILLS_ROOT/online-planner/skill.py"
    [ -f "$SKILL" ] || { echo "plan online: $SKILL missing" >&2; exit 1; }
    exec python3 "$SKILL" "$@"
    ;;
  offline)
    AGENT="$AGENTS_ROOT/high-planner/agent.py"
    [ -f "$AGENT" ] || { echo "plan offline: $AGENT missing" >&2; exit 1; }
    exec python3 "$AGENT" once "$@"
    ;;
  help|-h|--help|"") cat <<EOF
harness plan — dispatch a planner

usage:
  harness plan online   --goal-base/joint/cart <json> [--until-done]
  harness plan offline  --exp <id> --skill <name> --n N --intent <name>

online → $SKILLS_ROOT/online-planner/skill.py
offline → $AGENTS_ROOT/high-planner/agent.py
EOF
    [ "$mode" = help ] || [ "$mode" = "" ] || [ "$mode" = "-h" ] || [ "$mode" = "--help" ] && exit 0 || exit 2
    ;;
  *) echo "plan: unknown mode: $mode" >&2; exit 2 ;;
esac
