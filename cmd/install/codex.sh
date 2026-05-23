#!/usr/bin/env bash
# Install the Codex CLI. Idempotent — exits 0 if already installed.
set -euo pipefail
# shellcheck source=../../shlib/common.sh
. "$(dirname "$0")/../../shlib/common.sh"

if have codex; then
  ok "codex already installed at $(command -v codex)"
  exit 0
fi

CMD="${HARNESS_CODEX_INSTALL_CMD:-npm install -g @openai/codex}"

info "installing codex: $CMD"
if ! have npm && [[ "$CMD" == npm* ]]; then
  die "npm not found on PATH; install Node.js first or override HARNESS_CODEX_INSTALL_CMD"
fi

# shellcheck disable=SC2086
run sh -c "$CMD"

if have codex; then
  ok "codex installed: $(command -v codex)"
else
  warn "install command exited 0 but \`codex\` is not on PATH"
  warn "you may need to restart your shell or add the npm global bin dir to PATH"
fi
