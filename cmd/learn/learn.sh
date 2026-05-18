#!/usr/bin/env bash
# learn — dispatcher for the 3-tier orchestrator.
#
# The orchestrator lives at $HARNESS_SKILLS_ROOT/low-ingest/skill.py
# (default: ~/skills/low-ingest/skill.py). Per CLAUDE.md the harness
# itself ships no skill/agent content — everything is auto-discovered
# from ~/skills and ~/agents.
set -euo pipefail

ROOT="${HARNESS_ROOT:-$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../.." && pwd)}"
SKILLS_ROOT="${HARNESS_SKILLS_ROOT:-$HOME/skills}"
AGENTS_ROOT="${HARNESS_AGENTS_ROOT:-$HOME/agents}"
export HARNESS_ROOT HARNESS_SKILLS_ROOT="$SKILLS_ROOT" HARNESS_AGENTS_ROOT="$AGENTS_ROOT"

ORCH="$SKILLS_ROOT/low-ingest/skill.py"

if [ ! -f "$ORCH" ]; then
  echo "learn: orchestrator skill missing at $ORCH" >&2
  echo "       run 'harness skills pull' to clone the skills repo." >&2
  exit 1
fi

sub="${1:-help}"; shift || true

case "$sub" in
  start)
    mkdir -p "$ROOT/state/agents"
    if [ -f "$ROOT/state/agents/learn.pid" ]; then
      pid=$(cat "$ROOT/state/agents/learn.pid")
      if kill -0 "$pid" 2>/dev/null; then
        echo "learn: already running pid=$pid" >&2; exit 1
      fi
      rm -f "$ROOT/state/agents/learn.pid"
    fi
    daemon=0; extra=()
    while [ $# -gt 0 ]; do
      case "$1" in
        --daemon) daemon=1; shift ;;
        *) extra+=("$1"); shift ;;
      esac
    done
    if [ "$daemon" = 1 ]; then
      nohup python3 "$ORCH" start "${extra[@]}" \
        >>"$ROOT/state/agents/learn.log" 2>&1 &
      echo "learn: started pid=$!"
    else
      exec python3 "$ORCH" start "${extra[@]}"
    fi
    ;;
  stop|status|replan)
    exec python3 "$ORCH" "$sub" "$@"
    ;;
  help|-h|--help|"")
    cat <<EOF
harness learn — 3-tier orchestrator (low-ingest)

usage:
  harness learn start [--daemon] [--exp <id>]
  harness learn stop
  harness learn status
  harness learn replan

Orchestrator lives at: $ORCH
Skills under:         $SKILLS_ROOT
Agents under:         $AGENTS_ROOT
EOF
    [ "$sub" = help ] || [ "$sub" = "" ] || [ "$sub" = "-h" ] || [ "$sub" = "--help" ] && exit 0 || exit 2
    ;;
  *)
    echo "learn: unknown sub: $sub" >&2; exit 2 ;;
esac
