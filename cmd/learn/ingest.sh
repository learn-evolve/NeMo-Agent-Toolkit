#!/usr/bin/env bash
# ingest — dispatcher for the LLM-ingestion bundler.
#
# Subcommands:
#   bundle <skill> [--ts <ts>] [--target codex|claude|both]
#       Build a bundle for one eval run (defaults to the most recent).
#   bundle-all [--since <ts>]
#       Bundle every recent eval run under runs/_skill_eval/.
#   submit <skill> <ts> [--target codex|claude|both]
#       Bundle + POST to the local shim; persist the model's reply.
#
# The driver lives at $HARNESS_ROOT/bin/harness-ingest. Per AGENTS.md,
# this script is a thin shim around the Python driver — no orchestration
# logic here, just argv routing and PYTHONPATH plumbing.
set -euo pipefail

ROOT="${HARNESS_ROOT:-$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../.." && pwd)}"
export HARNESS_ROOT="$ROOT"
export PYTHONPATH="$ROOT/pylib:${PYTHONPATH:-}"

DRIVER="$ROOT/bin/harness-ingest"
if [ ! -x "$DRIVER" ]; then
  echo "harness ingest: driver missing or not executable at $DRIVER" >&2
  exit 1
fi

sub="${1:-help}"; shift || true

case "$sub" in
  bundle)
    exec python3 "$DRIVER" bundle "$@"
    ;;
  bundle-all)
    exec python3 "$DRIVER" bundle-all "$@"
    ;;
  submit)
    exec python3 "$DRIVER" submit "$@"
    ;;
  help|-h|--help|"")
    cat <<EOF
harness ingest — bundle per-skill eval runs into LLM-ingestion prompts

usage:
  harness ingest bundle <skill> [--ts <ts>] [--target codex|claude|both]
      Build a bundle.json for one eval run (defaults to the most recent).
      With --target also dumps the formatted prompt to disk.

  harness ingest bundle-all [--since <ts>]
      Walk runs/_skill_eval/ and bundle every run; --since filters by ts.

  harness ingest submit <skill> <ts> [--target codex|claude|both]
      Build the bundle, POST it to the local shim, save the reply to
      runs/_skill_eval/<skill>/<ts>/ingest_<target>.json. Best-effort:
      on shim error the bundle is still saved and the error is recorded.

env:
  HARNESS_LLM_SHIM_URL          base URL of the local LLM shim
                                (default: http://127.0.0.1:11435)
  HARNESS_INGEST_CODEX_MODEL    model name sent to chat completions
  HARNESS_INGEST_CLAUDE_MODEL   model name sent to messages
  HARNESS_INGEST_MAX_TOKENS     max_tokens cap (default: 4096)
  HARNESS_SKILLS_ROOT           skills root (default: \$HOME/skills)
  HARNESS_RUNS_ROOT             runs root   (default: \$HARNESS_ROOT/runs)

Output dirs:  $ROOT/runs/_skill_eval/<skill>/<ts>/
Driver:       $DRIVER
EOF
    [ "$sub" = help ] || [ "$sub" = "" ] || [ "$sub" = "-h" ] || [ "$sub" = "--help" ] && exit 0 || exit 2
    ;;
  *)
    echo "harness ingest: unknown sub: $sub" >&2
    echo "  try: harness ingest help" >&2
    exit 2
    ;;
esac
