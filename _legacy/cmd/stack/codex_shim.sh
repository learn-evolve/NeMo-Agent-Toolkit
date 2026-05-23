#!/usr/bin/env bash
# Compatibility alias. Prefer `harness llm-shim`.
exec "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/llm_shim.sh" "$@"
