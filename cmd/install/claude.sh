#!/usr/bin/env bash
# Install Anthropic's Claude Code CLI. Idempotent — exits 0 if already installed.
set -euo pipefail
# shellcheck source=../../shlib/common.sh
. "$(dirname "$0")/../../shlib/common.sh"

if have claude; then
  ok "claude already installed at $(command -v claude)"
  exit 0
fi

# User-overridable install command. Default: npm global install.
CMD="${HARNESS_CLAUDE_INSTALL_CMD:-npm install -g @anthropic-ai/claude-code}"

info "installing claude: $CMD"
if ! have npm && [[ "$CMD" == npm* ]]; then
  die "npm not found on PATH; install Node.js first or override HARNESS_CLAUDE_INSTALL_CMD"
fi

# shellcheck disable=SC2086
run sh -c "$CMD"

if have claude; then
  ok "claude installed: $(command -v claude)"
else
  warn "install command exited 0 but \`claude\` is not on PATH"
  warn "you may need to restart your shell or add the npm global bin dir to PATH"
fi
