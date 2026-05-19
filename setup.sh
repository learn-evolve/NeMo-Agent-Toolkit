#!/usr/bin/env bash
# One-shot bootstrap: detect → install missing → link shared → wire shell.
# Idempotent. Re-runnable. Honors HARNESS_DRY_RUN=1.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export HARNESS_ROOT="$ROOT"
# shellcheck source=shlib/common.sh
. "$ROOT/shlib/common.sh"

step() { printf '\n%s== %s ==%s\n' "$C_BOLD" "$*" "$C_RESET" >&2; }

step "1/6  detect"
bash "$ROOT/cmd/stack/detect.sh" || true

step "2/6  install missing"
for tool in claude openclaw; do
  bash "$ROOT/cmd/install/$tool.sh" || warn "install-$tool exited non-zero (continuing)"
done

# Python deps for ~/skills and ~/agents — managed via uv (pyproject.toml +
# uv.lock + .python-version). Sync only if uv is on PATH; otherwise emit a
# hint so the operator can install it.
if command -v uv >/dev/null 2>&1; then
  (cd "$ROOT" && uv sync) || warn "uv sync had failures (continuing)"
else
  warn "uv not on PATH — install with \`pip install --user uv\` then run \`cd $ROOT && uv sync\`"
fi

step "3/6  link shared assets"
bash "$ROOT/cmd/refs/link.sh"

step "4/6  link local mounts"
bash "$ROOT/cmd/refs/mounts.sh" link || warn "mounts link had failures (continuing)"

step "5/6  sync reference repos"
bash "$ROOT/cmd/refs/refs.sh" sync || warn "refs sync had failures (continuing)"

step "6/6  wire shell"
bash "$ROOT/shlib/shell.sh"

echo
ok "setup complete. Open a new shell or:  source $ROOT/env.sh"
