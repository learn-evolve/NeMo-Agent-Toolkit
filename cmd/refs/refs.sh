#!/usr/bin/env bash
# refs.sh — manage VCS reference imports listed in state/refs.conf.
# Each ref is force-synced to the tip of its tracked branch (origin/<branch>),
# so local edits in these dirs WILL be discarded. Treat them as read-only.
set -euo pipefail
# shellcheck source=../../shlib/common.sh
. "$(dirname "$0")/../../shlib/common.sh"

CONF="$HARNESS_STATE/refs.conf"

usage() {
  cat >&2 <<'EOF'
harness refs <subcommand>

  list                          show configured refs and current rev
  sync [name...]                clone-or-fast-pull each ref (default: all)
  add <name> <url> [branch]     append a ref to refs.conf
  path <name>                   print absolute path to ref checkout
EOF
}

# Read refs.conf as: name|url|branch|path. Skips comments/blanks.
read_refs() {
  [ -f "$CONF" ] || { warn "no refs.conf at $CONF"; return 0; }
  awk -F'|' '
    /^[[:space:]]*#/ { next }
    /^[[:space:]]*$/ { next }
    NF >= 3 { print $1 "|" $2 "|" $3 "|" ($4 ? $4 : "refs/" $1) }
  ' "$CONF"
}

resolve_path() {
  local rel="$1"
  case "$rel" in
    /*) echo "$rel" ;;
    *)  echo "$HARNESS_ROOT/$rel" ;;
  esac
}

cmd_list() {
  if [ ! -s "$CONF" ]; then warn "no refs configured"; return 0; fi
  printf '%-20s %-8s %-10s %s\n' NAME BRANCH REV PATH
  while IFS='|' read -r name url branch rel; do
    [ -n "$name" ] || continue
    local dir; dir=$(resolve_path "$rel")
    local rev="absent"
    if [ -d "$dir/.git" ]; then
      rev=$(git -C "$dir" rev-parse --short HEAD 2>/dev/null || echo "?")
    fi
    printf '%-20s %-8s %-10s %s\n' "$name" "$branch" "$rev" "$dir"
  done < <(read_refs)
}

# sync_one NAME URL BRANCH DIR
sync_one() {
  local name="$1" url="$2" branch="$3" dir="$4"
  if [ ! -d "$dir/.git" ]; then
    if [ -d "$dir" ]; then
      if [ -z "$(ls -A "$dir" 2>/dev/null)" ]; then
        run rmdir "$dir"
      else
        err "$name: $dir exists and is not a git repo (refusing to clobber)"
        return 1
      fi
    fi
    info "$name: cloning $url -> $dir"
    run git clone --branch "$branch" --single-branch "$url" "$dir"
    ok "$name: cloned @ $(git -C "$dir" rev-parse --short HEAD)"
    return 0
  fi

  # Existing checkout: verify origin, fetch, hard-reset to origin/<branch>.
  local actual_url
  actual_url=$(git -C "$dir" remote get-url origin 2>/dev/null || echo "")
  if [ -n "$actual_url" ] && [ "$actual_url" != "$url" ]; then
    warn "$name: origin is $actual_url (expected $url) — leaving alone"
    return 1
  fi
  local before
  before=$(git -C "$dir" rev-parse --short HEAD 2>/dev/null || echo "?")
  info "$name: fetching origin/$branch"
  run git -C "$dir" fetch --quiet --prune origin "$branch"
  run git -C "$dir" checkout --quiet "$branch"
  run git -C "$dir" reset --hard --quiet "origin/$branch"
  local after; after=$(git -C "$dir" rev-parse --short HEAD 2>/dev/null || echo "?")
  if [ "$before" = "$after" ]; then
    ok "$name: up-to-date @ $after"
  else
    ok "$name: $before -> $after"
  fi
}

cmd_sync() {
  local want=("$@")
  local synced=0 failed=0
  while IFS='|' read -r name url branch rel; do
    [ -n "$name" ] || continue
    if [ ${#want[@]} -gt 0 ]; then
      local match=0 w
      for w in "${want[@]}"; do [ "$w" = "$name" ] && match=1 && break; done
      [ $match -eq 1 ] || continue
    fi
    local dir; dir=$(resolve_path "$rel")
    if sync_one "$name" "$url" "$branch" "$dir"; then
      synced=$((synced + 1))
    else
      failed=$((failed + 1))
    fi
  done < <(read_refs)
  [ $failed -eq 0 ] || { err "refs sync: $failed failure(s)"; return 1; }
  ok "refs sync: $synced ref(s) ok"
}

cmd_add() {
  local name="${1:-}" url="${2:-}" branch="${3:-main}"
  [ -n "$name" ] && [ -n "$url" ] || { usage; return 2; }
  if grep -q "^$name|" "$CONF" 2>/dev/null; then
    err "ref '$name' already in $CONF"
    return 1
  fi
  ensure_dir "$HARNESS_STATE"
  is_dry || printf '%s|%s|%s|refs/%s\n' "$name" "$url" "$branch" "$name" >> "$CONF"
  ok "added ref '$name' -> $url ($branch)"
  info "run: harness refs sync $name"
}

cmd_path() {
  local name="${1:-}"
  [ -n "$name" ] || { usage; return 2; }
  while IFS='|' read -r n u b rel; do
    if [ "$n" = "$name" ]; then resolve_path "$rel"; return 0; fi
  done < <(read_refs)
  err "no such ref: $name"
  return 1
}

sub="${1:-list}"; shift || true
case "$sub" in
  list) cmd_list "$@" ;;
  sync) cmd_sync "$@" ;;
  add)  cmd_add  "$@" ;;
  path) cmd_path "$@" ;;
  -h|--help|help) usage ;;
  *) usage; exit 2 ;;
esac
