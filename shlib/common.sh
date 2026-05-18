# shellcheck shell=bash
# Sourced by cmd/ dispatchers. Provides logging, paths, helpers.

HARNESS_ROOT="${HARNESS_ROOT:-$HOME/.learning-harness}"
HARNESS_BIN="$HARNESS_ROOT/bin"
HARNESS_SHLIB="$HARNESS_ROOT/shlib"
HARNESS_CMD="$HARNESS_ROOT/cmd"
HARNESS_PYLIB="$HARNESS_ROOT/pylib"
HARNESS_CONTRACTS="$HARNESS_ROOT/contracts"
HARNESS_OE_SKILLS="$HARNESS_ROOT/oe-skills"
HARNESS_VENDOR="$HARNESS_ROOT/vendor"
HARNESS_STATE="$HARNESS_ROOT/state"
# Back-compat aliases (older scripts/skills still use these names).
HARNESS_LIB="$HARNESS_CMD"
HARNESS_SHARE="$HARNESS_CONTRACTS"
HARNESS_SKILLS_ROOT="${HARNESS_SKILLS_ROOT:-$HOME/skills}"
HARNESS_AGENTS_ROOT="${HARNESS_AGENTS_ROOT:-$HOME/agents}"
HARNESS_BOT_COLOR="${HARNESS_BOT_COLOR:-marswhite}"

CLAUDE_HOME="${CLAUDE_HOME:-$HOME/.claude}"
OPENCLAW_HOME="${OPENCLAW_HOME:-$HOME/.openclaw}"

if [ -t 1 ] && [ -z "${NO_COLOR:-}" ]; then
  C_RESET=$'\033[0m'; C_DIM=$'\033[2m'; C_BOLD=$'\033[1m'
  C_RED=$'\033[31m'; C_GREEN=$'\033[32m'; C_YELLOW=$'\033[33m'; C_BLUE=$'\033[34m'
else
  C_RESET=; C_DIM=; C_BOLD=; C_RED=; C_GREEN=; C_YELLOW=; C_BLUE=
fi

log()   { printf '%s\n' "$*" >&2; }
info()  { printf '%s[*]%s %s\n' "$C_BLUE" "$C_RESET" "$*" >&2; }
ok()    { printf '%s[\xe2\x9c\x93]%s %s\n' "$C_GREEN" "$C_RESET" "$*" >&2; }
warn()  { printf '%s[!]%s %s\n' "$C_YELLOW" "$C_RESET" "$*" >&2; }
err()   { printf '%s[x]%s %s\n' "$C_RED" "$C_RESET" "$*" >&2; }
die()   { err "$*"; exit 1; }
dim()   { printf '%s%s%s\n' "$C_DIM" "$*" "$C_RESET" >&2; }

have() { command -v "$1" >/dev/null 2>&1; }

# is_dry: true if HARNESS_DRY_RUN is set to non-empty.
is_dry() { [ -n "${HARNESS_DRY_RUN:-}" ]; }

# run: echo then execute, unless dry-run.
run() {
  dim "  \$ $*"
  is_dry && return 0
  "$@"
}

# ensure_dir: mkdir -p with dry-run support.
ensure_dir() {
  [ -d "$1" ] && return 0
  run mkdir -p "$1"
}

# symlink_safe SRC DST
#   Create DST as a symlink to SRC. Skip if DST is already that symlink.
#   If DST exists as a real file/dir, leave it alone and warn (unless --force).
symlink_safe() {
  local src="$1" dst="$2" force="${3:-}"
  if [ -L "$dst" ]; then
    local cur; cur=$(readlink "$dst")
    if [ "$cur" = "$src" ]; then
      ok "link ok: $dst -> $src"
      return 0
    fi
    if [ "$force" = "--force" ]; then
      warn "replacing link $dst (was -> $cur)"
      run rm "$dst"
    else
      warn "skip: $dst already links to $cur (use --force to replace)"
      return 0
    fi
  elif [ -e "$dst" ]; then
    # Safe-replace an empty directory; anything with content needs --force.
    if [ -d "$dst" ] && [ -z "$(ls -A "$dst" 2>/dev/null)" ]; then
      info "replacing empty dir $dst with link"
      run rmdir "$dst"
    elif [ "$force" = "--force" ]; then
      warn "removing existing $dst (--force)"
      run rm -rf "$dst"
    else
      warn "skip: $dst exists and is not a symlink (has content; use --force)"
      return 0
    fi
  fi
  ensure_dir "$(dirname "$dst")"
  run ln -s "$src" "$dst"
  ok "linked $dst -> $src"
}
