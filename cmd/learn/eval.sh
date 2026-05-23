#!/usr/bin/env bash
# eval — dispatcher for the end-to-end evaluation framework.
#
# Subcommands:
#   e2e <scenario>     run a scenario end-to-end (publish messages, capture
#                      bus + camera frames, emit a VLM-readable report)
#   report [<dir>]     re-render report.md for an eval run (default: most recent)
#   list               list eval runs by timestamp
#
# The driver lives at $HARNESS_ROOT/bin/harness-eval. All scenario YAMLs live
# under contracts/eval-scenarios/ — pass either a short name (e.g. `smoke`)
# or an absolute path.
set -euo pipefail

ROOT="${HARNESS_ROOT:-$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../.." && pwd)}"
export HARNESS_ROOT="$ROOT"
export PYTHONPATH="$ROOT/pylib:${PYTHONPATH:-}"

DRIVER="$ROOT/bin/harness-eval"
if [ ! -x "$DRIVER" ]; then
  echo "harness eval: driver missing or not executable at $DRIVER" >&2
  exit 1
fi

sub="${1:-help}"; shift || true

case "$sub" in
  e2e)
    if [ "$#" -lt 1 ]; then
      cat <<'EOF' >&2
usage: harness eval e2e <scenario>

<scenario> is either an absolute path to a scenario.yaml or a short name
that resolves to contracts/eval-scenarios/<name>.yaml.
EOF
      exit 2
    fi
    exec python3 "$DRIVER" e2e "$@"
    ;;
  report)
    exec python3 "$DRIVER" report "$@"
    ;;
  list|ls)
    exec python3 "$DRIVER" list "$@"
    ;;
  help|-h|--help|"")
    cat <<EOF
harness eval — end-to-end evaluation framework

usage:
  harness eval e2e <scenario>      run a scenario; emits runs/_eval/<ts>/
  harness eval report [<dir>]      re-render report.md for the run (default: latest)
  harness eval list                list eval runs by timestamp

Scenario YAMLs live at: $ROOT/contracts/eval-scenarios/
Output dirs land under:  $ROOT/runs/_eval/<timestamp>/
Driver:                  $DRIVER
EOF
    [ "$sub" = help ] || [ "$sub" = "-h" ] || [ "$sub" = "--help" ] || [ "$sub" = "" ] && exit 0 || exit 2
    ;;
  *)
    echo "harness eval: unknown sub: $sub" >&2
    echo "  try: harness eval help" >&2
    exit 2
    ;;
esac
