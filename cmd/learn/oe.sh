#!/usr/bin/env bash
# oe.sh — `harness oe <sub>` thin wrapper around the vendored OpenEvolve
# runner at $HARNESS_VENDOR/openevolve.
#
# Subcommands:
#
#   list                       list known projects under oe-skills/
#   run  <project> [--iterations N] [--no-shim] [forwarded args...]
#                              run a project end-to-end:
#                                 1. ensure the LLM shim is up (unless --no-shim)
#                                 2. invoke openevolve-run.py with the project's
#                                    initial program, evaluator and config
#                                 3. write outputs to runs/oe/<project>/<ts>/
#   stuck [--cycles N] [--no-shim] [--note "..."]
#                              "we're stuck on a bug" workflow:
#                                 1. gather recent failure context (trial.json,
#                                    proposal.diff, evt.log tail, narration)
#                                    into oe-skills/stuck/context/
#                                 2. run the `stuck` project for N cycles
#                                    (default 10) to produce a debug plan
#   path <project>             print the absolute project dir
#   help                       this message
#
# Projects live under oe-skills/<name>/ and must contain:
#   initial_program.{py,md}    seed program OE evolves
#   evaluator.py               module with evaluate(program_path) -> dict|EvaluationResult
#   config.yaml                openevolve config (LLM section should point at the shim)

set -euo pipefail
# shellcheck source=../../shlib/common.sh
. "$HARNESS_ROOT/shlib/common.sh" 2>/dev/null || \
  . "$(dirname "$0")/../../shlib/common.sh"

OE_ROOT="$HARNESS_VENDOR/openevolve"
OE_RUNNER="$OE_ROOT/openevolve-run.py"
PROJECTS_ROOT="$HARNESS_OE_SKILLS"
OUTPUTS_ROOT="$HARNESS_ROOT/runs/oe"
OE_MODEL="${HARNESS_OE_MODEL:-${HARNESS_REASONING_MODEL:-${LLM_SHIM_MODEL:-gpt-5.4-mini}}}"
OE_SECONDARY_MODEL="${HARNESS_OE_SECONDARY_MODEL:-${HARNESS_REASONING_SECONDARY_MODEL:-}}"
OE_API_BASE="${HARNESS_OE_API_BASE:-${HARNESS_REASONING_API_BASE:-http://127.0.0.1:11435/v1}}"

mkdir -p "$OUTPUTS_ROOT"

_resolve_project() {
  # Pick the initial_program file: prefer .py, then .md.
  local pdir="$1" cand
  for cand in initial_program.py initial_program.md initial_program.txt initial_program.json; do
    [ -f "$pdir/$cand" ] && { echo "$pdir/$cand"; return 0; }
  done
  return 1
}

cmd_list() {
  if [ ! -d "$PROJECTS_ROOT" ]; then
    info "no projects yet at $PROJECTS_ROOT"
    return 0
  fi
  local p
  ok "projects under $PROJECTS_ROOT:"
  for p in "$PROJECTS_ROOT"/*/; do
    [ -d "$p" ] || continue
    printf '  - %s\n' "$(basename "$p")"
  done >&2
}

cmd_path() {
  local name="${1:-}"; [ -n "$name" ] || die "usage: harness oe path <project>"
  echo "$PROJECTS_ROOT/$name"
}

cmd_run() {
  local name="${1:-}"; shift || true
  [ -n "$name" ] || die "usage: harness oe run <project> [openevolve flags...]"

  local pdir="$PROJECTS_ROOT/$name"
  [ -d "$pdir" ] || die "project not found: $pdir (try: harness oe list)"

  local initial; initial="$(_resolve_project "$pdir")" \
    || die "no initial_program.* under $pdir"
  local evaluator="$pdir/evaluator.py"
  local config="$pdir/config.yaml"
  [ -f "$evaluator" ] || die "missing evaluator.py at $evaluator"
  [ -f "$config" ]    || die "missing config.yaml at $config"
  [ -f "$OE_RUNNER" ] || die "openevolve runner missing at $OE_RUNNER"

  # Parse our flags out of the trailing args; the rest are forwarded.
  local want_shim=1
  local oe_args=()
  local has_primary_model=0
  local has_secondary_model=0
  local has_api_base=0
  while [ $# -gt 0 ]; do
    case "$1" in
      --no-shim) want_shim=0; shift ;;
      --primary-model) has_primary_model=1; oe_args+=("$1" "${2:?--primary-model needs a value}"); shift 2 ;;
      --primary-model=*) has_primary_model=1; oe_args+=("$1"); shift ;;
      --secondary-model) has_secondary_model=1; oe_args+=("$1" "${2:?--secondary-model needs a value}"); shift 2 ;;
      --secondary-model=*) has_secondary_model=1; oe_args+=("$1"); shift ;;
      --api-base) has_api_base=1; oe_args+=("$1" "${2:?--api-base needs a value}"); shift 2 ;;
      --api-base=*) has_api_base=1; oe_args+=("$1"); shift ;;
      *)         oe_args+=("$1"); shift ;;
    esac
  done

  if [ "$has_primary_model" = 0 ]; then
    oe_args=(--primary-model "$OE_MODEL" "${oe_args[@]}")
  fi
  if [ "$has_secondary_model" = 0 ] && [ -n "$OE_SECONDARY_MODEL" ]; then
    oe_args=(--secondary-model "$OE_SECONDARY_MODEL" "${oe_args[@]}")
  fi
  if [ "$has_api_base" = 0 ]; then
    oe_args=(--api-base "$OE_API_BASE" "${oe_args[@]}")
  fi

  if [ "$want_shim" = 1 ]; then
    info "ensuring llm-shim is up"
    bash "$HARNESS_CMD/stack/llm_shim.sh" up
  fi

  local ts; ts="$(date +%Y%m%d-%H%M%S)"
  local outdir="$OUTPUTS_ROOT/$name/$ts"
  mkdir -p "$outdir"
  info "oe run: project=$name initial=$(basename "$initial") model=$OE_MODEL api_base=$OE_API_BASE -> $outdir"
  dim "  config: $config"

  (
    cd "$OE_ROOT"
    export PYTHONPATH="$OE_ROOT${PYTHONPATH:+:$PYTHONPATH}"
    exec python3 "$OE_RUNNER" \
      "$initial" "$evaluator" \
      --config "$config" \
      --output "$outdir" \
      "${oe_args[@]}"
  )
}

cmd_stuck() {
  # Defaults
  local cycles=10
  local want_shim=1
  local note=""
  local dry=0
  while [ $# -gt 0 ]; do
    case "$1" in
      --cycles)   cycles="${2:?--cycles needs a value}"; shift 2 ;;
      --cycles=*) cycles="${1#*=}"; shift ;;
      --no-shim)  want_shim=0; shift ;;
      --note)     note="${2:?--note needs a value}"; shift 2 ;;
      --note=*)   note="${1#*=}"; shift ;;
      --dry-run|--dry) dry=1; shift ;;
      -h|--help)
        cat >&2 <<EOH
harness oe stuck [--cycles N] [--no-shim] [--note "..."] [--dry-run]

  Gather recent failure context from runs/, state/, and the bus, then
  evolve a debug plan for N cycles (default 10). Output lands in
  $OUTPUTS_ROOT/stuck/<timestamp>/.

  --note "..."     attach a free-text note describing what you're stuck on
  --dry-run        gather context and print where it would go; skip the run
EOH
        return 0 ;;
      *) die "unknown flag for stuck: $1" ;;
    esac
  done

  local pdir="$PROJECTS_ROOT/stuck"
  [ -d "$pdir" ] || die "stuck project not found at $pdir"

  local ctxdir="$pdir/context"
  rm -rf "$ctxdir" && mkdir -p "$ctxdir"

  info "oe stuck: gathering context -> $ctxdir"
  local gather="$HARNESS_CMD/learn/oe_gather_context.py"
  [ -f "$gather" ] || die "gather script missing: $gather"
  python3 "$gather" --out "$ctxdir" --note "$note" \
    --harness-root "$HARNESS_ROOT" \
    || warn "context gather returned non-zero (continuing)"

  ok "context bundled:"
  find "$ctxdir" -maxdepth 2 -type f -printf '  %p (%s bytes)\n' >&2 || true

  if [ "$dry" = 1 ]; then
    ok "dry-run: would invoke oe with --iterations $cycles"
    return 0
  fi

  local run_args=(--iterations "$cycles")
  [ "$want_shim" = 0 ] && run_args+=(--no-shim)
  cmd_run stuck "${run_args[@]}"
}

usage() {
  cat >&2 <<EOF
harness oe <subcommand>

  list                          list projects under $PROJECTS_ROOT
  run <project> [args...]       run a project end-to-end; auto-starts llm-shim
                                (--no-shim to skip; remaining args forwarded to
                                openevolve-run.py, e.g. --iterations 5)
  stuck [--cycles N]            gather recent failure context and evolve a
                                debug plan for N cycles (default 10)
  path <project>                print absolute path of a project dir
  help                          this message
EOF
}

sub="${1:-help}"; shift || true
case "$sub" in
  list)   cmd_list "$@" ;;
  run)    cmd_run "$@" ;;
  stuck)  cmd_stuck "$@" ;;
  path)   cmd_path "$@" ;;
  help|-h|--help|"") usage ;;
  *) usage; exit 2 ;;
esac
