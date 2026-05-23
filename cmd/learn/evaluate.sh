#!/usr/bin/env bash
set -euo pipefail
ROOT="${HARNESS_ROOT:-$HOME/.learning-harness}"
export HARNESS_ROOT="$ROOT"
export PYTHONPATH="$ROOT/pylib:${PYTHONPATH:-}"
exec python3 -m harness.stage_evaluator "$@"
