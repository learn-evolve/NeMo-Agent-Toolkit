#!/usr/bin/env bash
# hf — thin wrapper around bin/hf_push.py. Per AGENTS.md rule 2 the
# dispatcher does no upload logic; that lives in hf_push.py.
set -euo pipefail

ROOT="${HARNESS_ROOT:-$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../.." && pwd)}"
PUSH="$ROOT/bin/hf_push.py"

usage() {
  cat >&2 <<'EOF'
harness hf <subcommand>

  trial <trial-dir>            push one trial dir to its skill-episodes dataset
  skill <name>                  push one ~/skills/<name>/ as a snapshot dataset
  experiment <exp_id>           push runs/exp-<id>/ (plus plan.json) as a bundle
  messages <exp_id>             push state/messages/<exp_id>/ central LLM log

env knobs:
  HARNESS_HF_OFF=1              hard-disable (still emits evt.log hf.push.skipped)
  HF_TOKEN                      required for upload
  HF_NAMESPACE                  default: innate-inc
  HF_VISIBILITY                 public|private (default: private)
  HF_REPO_OVERRIDE              override computed repo_id verbatim
  HF_BRANCH                     default: main
EOF
}

[ -x "$PUSH" ] || { echo "harness hf: $PUSH missing or not executable" >&2; exit 2; }

sub="${1:-}"; shift || true
case "$sub" in
  trial|skill|experiment|messages)
    exec python3 "$PUSH" "$sub" "$@"
    ;;
  -h|--help|help|"")
    usage; exit 0
    ;;
  *)
    echo "harness hf: unknown sub: $sub" >&2
    usage
    exit 2
    ;;
esac
