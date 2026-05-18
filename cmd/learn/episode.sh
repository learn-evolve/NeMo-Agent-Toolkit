#!/usr/bin/env bash
# episode — dispatcher for the episode-close skill (manual HF push).
set -euo pipefail

SKILLS_ROOT="${HARNESS_SKILLS_ROOT:-$HOME/skills}"
SKILL="$SKILLS_ROOT/episode-close/skill.py"

[ -f "$SKILL" ] || { echo "episode: $SKILL missing (run 'harness skills pull')" >&2; exit 1; }

sub="${1:-help}"; shift || true
case "$sub" in
  close)
    [ $# -ge 1 ] || { echo "usage: harness episode close <trial-dir>" >&2; exit 2; }
    exec python3 "$SKILL" close "$@"
    ;;
  help|-h|--help|"") cat <<'EOF'
harness episode — manual HF push for a trial dir

usage:
  harness episode close <trial-dir>   sync HF push (gated by HARNESS_HF_OFF / HF_TOKEN)
EOF
    [ "$sub" = help ] || [ "$sub" = "" ] || [ "$sub" = "-h" ] || [ "$sub" = "--help" ] && exit 0 || exit 2
    ;;
  *) echo "episode: unknown sub: $sub" >&2; exit 2 ;;
esac
