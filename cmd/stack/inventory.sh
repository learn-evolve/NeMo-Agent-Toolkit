#!/usr/bin/env bash
# inventory.sh — `harness inventory` entrypoint.
# Thin shim into pylib/harness/inventory.py, which walks ~/skills/* and
# ~/agents/* and prints either a JSON form (--json) or a human table.
set -euo pipefail
# shellcheck source=../../shlib/common.sh
. "$(dirname "$0")/../../shlib/common.sh"

export PYTHONPATH="$HARNESS_PYLIB${PYTHONPATH:+:$PYTHONPATH}"
exec python3 -m harness.inventory "$@"
