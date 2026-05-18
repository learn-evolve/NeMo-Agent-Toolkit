#!/usr/bin/env bash
# mounts.sh — local symlink mounts (working trees that live elsewhere on disk).
# Unlike refs.sh, mounts are NEVER written to by the harness — we just symlink.
set -euo pipefail
# shellcheck source=../../shlib/common.sh
. "$(dirname "$0")/../../shlib/common.sh"

CONF="$HARNESS_STATE/mounts.conf"

usage() {
  cat >&2 <<'EOF'
harness mounts <subcommand>

  list                          show configured mounts and link status
  link [--force]                create symlinks for each configured mount
  add <name> <source> [path]    register a local source dir to mount
  path <name>                   print absolute path of the mount inside harness
EOF
}

read_mounts() {
  [ -f "$CONF" ] || return 0
  awk -F'|' '
    /^[[:space:]]*#/ { next }
    /^[[:space:]]*$/ { next }
    NF >= 2 { print $1 "|" $2 "|" ($3 ? $3 : $1) }
  ' "$CONF"
}

expand() {
  # Expand $HOME and ~ in conf values without invoking eval.
  local v="$1"
  v="${v//\$HOME/$HOME}"
  case "$v" in "~"*) v="$HOME${v#~}" ;; esac
  echo "$v"
}

resolve_path() {
  local rel="$1"
  case "$rel" in
    /*) echo "$rel" ;;
    *)  echo "$HARNESS_ROOT/$rel" ;;
  esac
}

cmd_list() {
  if [ ! -s "$CONF" ]; then warn "no mounts configured"; return 0; fi
  printf '%-16s %-8s %-40s %s\n' NAME STATE SOURCE LINK
  while IFS='|' read -r name src rel; do
    [ -n "$name" ] || continue
    local s; s=$(expand "$src")
    local d; d=$(resolve_path "$rel")
    local state
    if [ ! -e "$s" ]; then state="src-missing"
    elif [ -L "$d" ] && [ "$(readlink "$d")" = "$s" ]; then state="linked"
    elif [ -L "$d" ]; then state="other-link"
    elif [ -e "$d" ]; then state="non-link"
    else state="unlinked"; fi
    printf '%-16s %-8s %-40s %s\n' "$name" "$state" "$s" "$d"
  done < <(read_mounts)
}

cmd_link() {
  local force=""
  for a in "$@"; do [ "$a" = "--force" ] && force="--force"; done
  local count=0
  while IFS='|' read -r name src rel; do
    [ -n "$name" ] || continue
    local s; s=$(expand "$src")
    local d; d=$(resolve_path "$rel")
    if [ ! -e "$s" ]; then warn "$name: source $s missing — skipping"; continue; fi
    symlink_safe "$s" "$d" "$force"
    count=$((count + 1))
  done < <(read_mounts)
  ok "mounts link: $count entr(y|ies)"
}

cmd_add() {
  local name="${1:-}" src="${2:-}" rel="${3:-}"
  [ -n "$name" ] && [ -n "$src" ] || { usage; return 2; }
  [ -n "$rel" ] || rel="$name"
  if grep -q "^$name|" "$CONF" 2>/dev/null; then err "mount '$name' already exists"; return 1; fi
  ensure_dir "$HARNESS_STATE"
  is_dry || printf '%s|%s|%s\n' "$name" "$src" "$rel" >> "$CONF"
  ok "added mount '$name' -> $src"
  info "run: harness mounts link"
}

cmd_path() {
  local name="${1:-}"
  [ -n "$name" ] || { usage; return 2; }
  while IFS='|' read -r n s rel; do
    [ "$n" = "$name" ] && { resolve_path "$rel"; return 0; }
  done < <(read_mounts)
  err "no such mount: $name"
  return 1
}

sub="${1:-list}"; shift || true
case "$sub" in
  list) cmd_list "$@" ;;
  link) cmd_link "$@" ;;
  add)  cmd_add  "$@" ;;
  path) cmd_path "$@" ;;
  -h|--help|help) usage ;;
  *) usage; exit 2 ;;
esac
