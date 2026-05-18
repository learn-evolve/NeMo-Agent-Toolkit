#!/usr/bin/env bash
# aagents — manage ~/agents as a git-backed shareable agent collection.
#
# Named with leading 'a' to avoid colliding with the existing
# `harness agents` (which wraps innate-os agents). bin/harness maps
# `agents-share` → this script.
set -euo pipefail

AGENTS_ROOT="${HARNESS_AGENTS_ROOT:-$HOME/agents}"
COLOR="${HARNESS_BOT_COLOR:-marswhite}"
case "$COLOR" in marswhite) PEER=marsblack ;; marsblack) PEER=marswhite ;;
  *) echo "agents-share: bad HARNESS_BOT_COLOR=$COLOR" >&2; exit 2 ;;
esac
GH_ORG="${HARNESS_GH_ORG:-innate-inc}"
OWN_REMOTE="git@github.com:${GH_ORG}/${COLOR}-agents.git"
PEER_REMOTE="git@github.com:${GH_ORG}/${PEER}-agents.git"
PEER_ROOT="${HARNESS_AGENTS_PEER_ROOT:-$HOME/agents.peer}"

mkdir -p "$AGENTS_ROOT"

_count() { local f="$1"; [ -f "$f" ] && wc -l < "$f" || echo 0; }

sub="${1:-help}"; shift || true
case "$sub" in
  list)
    printf "%-24s %-8s %-8s %s\n" "AGENT" "SUCCESS" "FAILURE" "PATH"
    for d in "$AGENTS_ROOT"/*/; do
      [ -d "$d" ] || continue
      name=$(basename "$d")
      s=$(_count "$d/success.jsonl")
      f=$(_count "$d/failure.jsonl")
      printf "%-24s %-8s %-8s %s\n" "$name" "$s" "$f" "$d"
    done
    ;;
  new)
    [ $# -ge 1 ] || { echo "usage: harness agents-share new <name>" >&2; exit 2; }
    name="$1"
    dir="$AGENTS_ROOT/$name"
    [ -e "$dir" ] && { echo "agents-share new: $dir exists" >&2; exit 1; }
    mkdir -p "$dir/success" "$dir/failure" "$dir/prompts" "$dir/tools"
    touch "$dir/success/.gitkeep" "$dir/failure/.gitkeep"
    cat >"$dir/AGENT.md" <<MD
---
name: $name
description: <one-line description>
metadata:
  type: harness_agent
  tier: <mid|high>
---

# $name — TODO

What this agent does.

## CLI

\`\`\`sh
python3 $AGENTS_ROOT/$name/agent.py serve
\`\`\`
MD
    cat >"$dir/agent.py" <<'PY'
#!/usr/bin/env python3
"""TODO: agent description."""
import sys

def main(argv):
    print("TODO: implement agent")
    return 0

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
PY
    chmod +x "$dir/agent.py"
    echo "agents-share: created $dir"
    ;;
  publish)
    msg="${1:-update agents}"
    cd "$AGENTS_ROOT"
    if [ ! -d .git ]; then
      echo "agents-share publish: $AGENTS_ROOT is not a git repo." >&2
      echo "  init with: git -C $AGENTS_ROOT init && git -C $AGENTS_ROOT remote add origin $OWN_REMOTE" >&2
      exit 1
    fi
    git add -A
    if git diff --cached --quiet; then
      echo "agents-share publish: nothing to commit"; exit 0
    fi
    git commit -m "$msg"
    git push origin HEAD
    ;;
  pull)
    peer=0
    [ "${1:-}" = "--peer" ] && peer=1
    if [ "$peer" = 1 ]; then
      if [ ! -d "$PEER_ROOT/.git" ]; then
        git clone "$PEER_REMOTE" "$PEER_ROOT"
      else
        cd "$PEER_ROOT"; git pull --ff-only
      fi
    else
      if [ ! -d "$AGENTS_ROOT/.git" ]; then
        echo "agents-share pull: $AGENTS_ROOT is not a git repo." >&2
        echo "  clone with: git clone $OWN_REMOTE $AGENTS_ROOT" >&2; exit 1
      fi
      cd "$AGENTS_ROOT"; git pull --ff-only
    fi
    ;;
  peer-list)
    [ -d "$PEER_ROOT" ] || { echo "agents-share peer-list: $PEER_ROOT missing" >&2; exit 1; }
    printf "%-24s %-8s %-8s %s\n" "AGENT" "SUCCESS" "FAILURE" "PATH"
    for d in "$PEER_ROOT"/*/; do
      [ -d "$d" ] || continue
      name=$(basename "$d")
      s=$(_count "$d/success.jsonl")
      f=$(_count "$d/failure.jsonl")
      printf "%-24s %-8s %-8s %s\n" "$name" "$s" "$f" "$d"
    done
    ;;
  peer-import)
    [ $# -ge 1 ] || { echo "usage: harness agents-share peer-import <name>" >&2; exit 2; }
    name="$1"
    src="$PEER_ROOT/$name"; dst="$AGENTS_ROOT/$name"
    [ -d "$src" ] || { echo "peer-import: $src missing" >&2; exit 1; }
    [ -e "$dst" ] && { echo "peer-import: $dst exists" >&2; exit 1; }
    cp -r "$src" "$dst"
    : > "$dst/success.jsonl" 2>/dev/null || true
    : > "$dst/failure.jsonl" 2>/dev/null || true
    echo "agents-share peer-import: imported $name. Review + commit."
    ;;
  status)
    cd "$AGENTS_ROOT"
    [ -d .git ] && git status || ls -la
    ;;
  help|-h|--help|"") cat <<EOF
harness agents-share — manage ~/agents (bot color: $COLOR; peer: $PEER)

  harness agents-share list                  local agents + outcome counts
  harness agents-share new <name>            scaffold a new agent
  harness agents-share publish [<msg>]       git push own repo ($OWN_REMOTE)
  harness agents-share pull [--peer]         git pull own (or peer's into ~/agents.peer)
  harness agents-share peer-list             what's in the peer's checkout
  harness agents-share peer-import <name>    copy peer's agent into own tree
  harness agents-share status                git status of ~/agents
EOF
    [ "$sub" = help ] || [ "$sub" = "" ] || [ "$sub" = "-h" ] || [ "$sub" = "--help" ] && exit 0 || exit 2
    ;;
  *) echo "agents-share: unknown sub: $sub" >&2; exit 2 ;;
esac
