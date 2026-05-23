#!/usr/bin/env bash
# skill_eval — dispatcher for the per-skill evaluation framework.
#
# Subcommands:
#   run <skill>            run eval for one skill
#   all                    run eval for every ~/skills/<name>/eval/ that exists
#   list                   list past runs
#   report <skill> <ts>    re-render report.md for a past run
#
# Driver: $HARNESS_ROOT/bin/harness-skill-eval
# Meta-skill: ~/skills/_skill_eval/skill.py
set -euo pipefail

ROOT="${HARNESS_ROOT:-$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../.." && pwd)}"
export HARNESS_ROOT="$ROOT"
export PYTHONPATH="$ROOT/pylib:${PYTHONPATH:-}"

DRIVER="$ROOT/bin/harness-skill-eval"
if [ ! -x "$DRIVER" ]; then
  echo "harness skill-eval: driver missing or not executable at $DRIVER" >&2
  exit 1
fi

sub="${1:-help}"; shift || true

case "$sub" in
  run)
    if [ "$#" -lt 1 ]; then
      cat <<'EOF' >&2
usage: harness skill-eval run <skill> [--scenarios PATH] [--out DIR] [--no-llm]

<skill> is a directory name under ~/skills/. The skill's
eval/scenarios.yaml + eval/expected.yaml must exist, or be supplied via
--scenarios.
EOF
      exit 2
    fi
    exec python3 "$DRIVER" run "$@"
    ;;
  all)
    exec python3 "$DRIVER" all "$@"
    ;;
  list|ls)
    exec python3 "$DRIVER" list "$@"
    ;;
  report)
    if [ "$#" -lt 2 ]; then
      echo "usage: harness skill-eval report <skill> <ts>" >&2
      exit 2
    fi
    exec python3 "$DRIVER" report "$@"
    ;;
  help|-h|--help|"")
    cat <<EOF
harness skill-eval — per-skill evaluation framework

usage:
  harness skill-eval run <skill> [--scenarios PATH] [--out DIR]
      run the meta-skill against one skill; emits
      runs/_skill_eval/<skill>/<ts>/
  harness skill-eval all
      run eval for every ~/skills/<name>/ that ships an eval/ directory
  harness skill-eval list
      list past per-skill eval runs
  harness skill-eval report <skill> <ts>
      re-render report.md for a captured run

Meta-skill:    \$HARNESS_SKILLS_ROOT/_skill_eval/SKILL.md
Driver:        $DRIVER
Output dir:    $ROOT/runs/_skill_eval/<skill>/<ts>/
EOF
    [ "$sub" = help ] || [ "$sub" = "-h" ] || [ "$sub" = "--help" ] || [ "$sub" = "" ] && exit 0 || exit 2
    ;;
  *)
    echo "harness skill-eval: unknown sub: $sub" >&2
    echo "  try: harness skill-eval help" >&2
    exit 2
    ;;
esac
