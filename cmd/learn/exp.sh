#!/usr/bin/env bash
# exp — experiment lifecycle dispatcher (auto-discovered agents).
set -euo pipefail
AGENTS_ROOT="${HARNESS_AGENTS_ROOT:-$HOME/agents}"

sub="${1:-help}"; shift || true
case "$sub" in
  plan)
    AGENT="$AGENTS_ROOT/high-planner/agent.py"
    [ -f "$AGENT" ] || { echo "exp plan: $AGENT missing" >&2; exit 1; }
    exec python3 "$AGENT" once "$@"
    ;;
  run)
    AGENT="$AGENTS_ROOT/mid-skill-tester/agent.py"
    [ -f "$AGENT" ] || { echo "exp run: $AGENT missing (Phase B agent)" >&2; exit 1; }
    exec python3 "$AGENT" run "$@"
    ;;
  consolidate)
    AGENT="$AGENTS_ROOT/high-postmortem/agent.py"
    [ -f "$AGENT" ] || { echo "exp consolidate: $AGENT missing" >&2; exit 1; }
    exec python3 "$AGENT" once "$@"
    ;;
  eval)
    echo "exp eval: not implemented (high-postmortem eval mode, Phase B)" >&2; exit 1 ;;
  help|-h|--help|"") cat <<EOF
harness exp — experiment lifecycle

  harness exp plan        --exp <id> --skill <name> --n N --intent <name>
  harness exp run         <plan-json>                  (Phase B agent)
  harness exp consolidate <trial-dir>
  harness exp eval        <exp-id>                     (Phase B)

Dispatches to $AGENTS_ROOT/{high-planner,mid-skill-tester,high-postmortem}.
EOF
    [ "$sub" = help ] || [ "$sub" = "" ] || [ "$sub" = "-h" ] || [ "$sub" = "--help" ] && exit 0 || exit 2
    ;;
  *) echo "exp: unknown sub: $sub" >&2; exit 2 ;;
esac
