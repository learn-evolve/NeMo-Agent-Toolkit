#!/usr/bin/env bash
# hf — thin wrapper around bin/hf_push.py. Per AGENTS.md rule 2 the
# dispatcher does no upload logic; that lives in hf_push.py.
set -euo pipefail

ROOT="${HARNESS_ROOT:-$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../.." && pwd)}"
PUSH="$ROOT/bin/hf_push.py"

usage() {
  cat >&2 <<'EOF'
harness hf <subcommand>

  trial <trial-dir>             push one trial dir to its skill-episodes dataset
  skill <name>                  push one ~/skills/<name>/ as a snapshot dataset
  experiment <exp_id>           push runs/exp-<id>/ (plus plan.json) as a bundle
  messages <exp_id>             push state/messages/<exp_id>/ central LLM log
  skill-eval <skill> [opts]     push one per-skill eval run to the eval dataset
      --ts <YYYYmmddTHHMMSSZ>     pick a specific ts dir (default: latest)
      --dry-run                   write manifest + stage bag, skip the network
      --no-bag                    do not bundle a rosbag clip
      --repo <id>                 override target dataset (default:
                                  $HARNESS_HF_EVAL_REPO or innate-inc/skill-eval-runs)

env knobs:
  HARNESS_HF_OFF=1              hard-disable every HF push
  HARNESS_HF_EVAL_OFF=1         disable only the per-skill eval push
  HARNESS_HF_EVAL_REPO          default eval dataset repo_id
  HARNESS_HF_EVAL_BAG_CAP_MB    cap rosbag bundle size (default: 100 MB)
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
  trial|skill|experiment|messages|skill-eval|eval)
    # `eval` is an alias for `skill-eval` so the bin/hf_push.py CLI stays
    # symmetrical with the dispatcher (`harness hf eval <skill>` works too).
    if [ "$sub" = "skill-eval" ]; then
      sub="eval"
    fi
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
