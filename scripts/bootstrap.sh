#!/usr/bin/env bash
# Bootstrap helper: install uv, sync workspace, verify Python 3.12.
# Phase 0 stub — completes once Phase 1 lands real subcommands.
set -euo pipefail

if ! command -v uv >/dev/null 2>&1; then
    echo "uv is not installed. See https://docs.astral.sh/uv/getting-started/installation/" >&2
    exit 1
fi

if [[ ! -f .python-version ]]; then
    echo ".python-version missing; this script must run from the harness root." >&2
    exit 1
fi

PY_REQ=$(cat .python-version)
echo "uv: managing Python ${PY_REQ}"

# uv will install the requested Python if missing.
uv python install "${PY_REQ}" || true

echo "uv sync --all-extras (workspace install)"
uv sync --all-extras

echo "Done. Run 'uv run pytest' to validate."
