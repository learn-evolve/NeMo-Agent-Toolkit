#!/usr/bin/env bash
# exp.sh — `harness exp <sub>` entrypoint. Thin wrapper around the
# harness_evolution package (control/ + evolution/ must be importable).
set -euo pipefail
# shellcheck source=common.sh
. "$(dirname "$0")/common.sh"

PYBIN="${PYTHON:-python3}"
PYPATH_ARGS="$HARNESS_ROOT/control:$HARNESS_ROOT/evolution"

usage() {
  cat >&2 <<'EOF'
harness exp <subcommand>

  list                            list known experiments under runs/
  plan <skill> [--n N] [--intent "..."] [--out PATH] [--use-claude]
                                  emit an ExperimentPlan JSON (Stub or Claude planner)
  show <run_id>                   print summary + trial counts for one experiment
  consolidate <run_dir>           invoke the Consolidator on a finished experiment
  run <plan.json>                 NOT YET WIRED — runner agent in flight
  eval <run_id> [--n N]           NOT YET WIRED — evaluator agent in flight

Env:
  HARNESS_DEFAULT_TRIALS_PER_EXP   default --n when omitted (default 50)
EOF
}

# Resolve python imports against control/ + evolution/, regardless of caller cwd.
py() { PYTHONPATH="$PYPATH_ARGS:${PYTHONPATH:-}" "$PYBIN" "$@" ; }

cmd_list() {
  local runs="$HARNESS_ROOT/runs"
  [ -d "$runs" ] || { warn "no runs/ dir yet"; return 0; }
  printf '%-32s %-10s %s\n' EXP_ID TRIALS PATH
  shopt -s nullglob
  local d n
  for d in "$runs"/exp-*; do
    [ -d "$d" ] || continue
    n=0
    [ -d "$d/trials" ] && n=$(find "$d/trials" -maxdepth 1 -mindepth 1 -type d 2>/dev/null | wc -l)
    printf '%-32s %-10s %s\n' "$(basename "$d")" "$n" "$d"
  done
  shopt -u nullglob
}

cmd_plan() {
  local skill="${1:-}" ; shift || true
  [ -n "$skill" ] || { err "usage: harness exp plan <skill> [--n N] [--intent ...] [--out PATH] [--use-claude]"; return 2; }
  local n="${HARNESS_DEFAULT_TRIALS_PER_EXP:-50}"
  local intent="exploration"
  local out=""
  local use_claude=0
  while [ $# -gt 0 ]; do
    case "$1" in
      --n)          n="$2"; shift 2 ;;
      --intent)     intent="$2"; shift 2 ;;
      --out)        out="$2"; shift 2 ;;
      --use-claude) use_claude=1; shift ;;
      *) die "unknown arg: $1" ;;
    esac
  done
  [ -z "$out" ] && out="$HARNESS_ROOT/runs/plans/$(date -u +%Y%m%dT%H%M%SZ)-${skill}.json"
  ensure_dir "$(dirname "$out")"
  local planner_class="StubPlanner"
  [ "$use_claude" = 1 ] && planner_class="ClaudePlanner"
  info "planning: skill=$skill n=$n planner=$planner_class out=$out"
  py - "$skill" "$n" "$intent" "$out" "$planner_class" <<'EOF'
import json, sys, os
skill, n, intent, out, cls = sys.argv[1], int(sys.argv[2]), sys.argv[3], sys.argv[4], sys.argv[5]
from harness_evolution import StubPlanner, ClaudePlanner
from harness_control.ids import new_exp_id
P = {"StubPlanner": StubPlanner, "ClaudePlanner": ClaudePlanner}[cls]()
exp_id = new_exp_id()
trials = list(P.stream_plan(skill=skill, baseline_version="HEAD", intent=intent, n=n, exp_id=exp_id))
plan = {
    "exp_id": exp_id, "skill": skill, "baseline_skill_version": "HEAD",
    "intent": intent,
    "trials": [t.model_dump() for t in trials],
    "branch": f"skill/{skill}/{exp_id}",
    "claude_model": os.environ.get("HARNESS_CLAUDE_PLANNER_MODEL", "claude-opus-4-7"),
    "issued_at": exp_id.removeprefix("exp-"),
}
with open(out, "w") as f:
    json.dump(plan, f, indent=2)
print(f"wrote {out} ({len(trials)} trials)")
EOF
  ok "plan written: $out"
}

cmd_show() {
  local run_id="${1:-}"
  [ -n "$run_id" ] || die "usage: harness exp show <run_id>"
  local dir="$HARNESS_ROOT/runs/$run_id"
  [ -d "$dir" ] || die "no such run: $dir"
  ls -la "$dir" | head -20
}

cmd_consolidate() {
  local run_dir="${1:-}"
  [ -n "$run_dir" ] || die "usage: harness exp consolidate <run_dir>"
  case "$run_dir" in /*) ;; *) run_dir="$HARNESS_ROOT/runs/$run_dir" ;; esac
  [ -d "$run_dir" ] || die "no such run dir: $run_dir"
  info "consolidating: $run_dir"
  py - "$run_dir" <<'EOF'
import sys
from harness_evolution import Consolidator
result = Consolidator().consolidate(sys.argv[1])
print(f"success_rate={result.success_rate:.3f}  n_trials={result.n_trials}  publishable={result.publishable}")
print(f"out_dir={result.out_dir}")
for art in result.artifacts:
    print(f"  - {art}")
EOF
}

cmd_run()  { warn "harness exp run: not yet wired (trial-runner CLI hookup pending integration of all in-flight agents)"; }
cmd_eval() { warn "harness exp eval: not yet wired (evaluator CLI hookup pending integration)"; }

sub="${1:-}"; shift || true
case "$sub" in
  list)         cmd_list "$@" ;;
  plan)         cmd_plan "$@" ;;
  show)         cmd_show "$@" ;;
  consolidate)  cmd_consolidate "$@" ;;
  run)          cmd_run "$@" ;;
  eval)         cmd_eval "$@" ;;
  -h|--help|help|"") usage ;;
  *) usage; exit 2 ;;
esac
