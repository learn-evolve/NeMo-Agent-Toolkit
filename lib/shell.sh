#!/usr/bin/env bash
# Append a source line for env.sh to ~/.zshrc and ~/.bashrc. Idempotent.
set -euo pipefail
# shellcheck source=common.sh
. "$(dirname "$0")/common.sh"

MARKER='# learning-harness'
LINE='[ -f "$HOME/.learning-harness/env.sh" ] && . "$HOME/.learning-harness/env.sh"'

wire_rc() {
  local rc="$1"
  if [ ! -e "$rc" ]; then
    info "creating $rc"
    is_dry || : > "$rc"
  fi
  if grep -qsF "$LINE" "$rc"; then
    ok "$rc already sources env.sh"
    return 0
  fi
  info "appending source line to $rc"
  if is_dry; then
    dim "  + $MARKER"
    dim "  + $LINE"
    return 0
  fi
  {
    printf '\n%s\n' "$MARKER"
    printf '%s\n' "$LINE"
  } >> "$rc"
  ok "wired $rc"
}

# Wire whichever shells the user has rc files for; create both for portability.
wire_rc "$HOME/.zshrc"
wire_rc "$HOME/.bashrc"
