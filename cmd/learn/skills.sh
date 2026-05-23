#!/usr/bin/env bash
# skills — manage ~/skills as a git-backed shareable skill collection.
#
# Bot color identity: HARNESS_BOT_COLOR ∈ {marswhite, marsblack}; default marswhite.
# The own-repo is ${color}-skills; the peer repo is the opposite color.
#
# Subcommands:
#   list                       list discovered skills with success/failure counts
#   new <name>                 scaffold a new skill dir (+ SKILL.md, skill.py stub)
#   publish [<message>]        git add + commit + push the own ~/skills repo
#   pull [--peer]              git pull own repo (default) or the peer's into ~/skills.peer
#   peer-list                  list skills present in the peer's checkout
#   peer-import <name>         copy a skill from ~/skills.peer into ~/skills (manual review!)
#   status                     git status of ~/skills
#
# Per AGENTS.md, this is a thin dispatcher around git + filesystem.
set -euo pipefail

SKILLS_ROOT="${HARNESS_SKILLS_ROOT:-$HOME/skills}"
COLOR="${HARNESS_BOT_COLOR:-marswhite}"
case "$COLOR" in marswhite) PEER=marsblack ;; marsblack) PEER=marswhite ;;
  *) echo "skills: unknown HARNESS_BOT_COLOR=$COLOR (expected marswhite|marsblack)" >&2; exit 2 ;;
esac
GH_ORG="${HARNESS_GH_ORG:-innate-inc}"
OWN_REMOTE="git@github.com:${GH_ORG}/${COLOR}-skills.git"
PEER_REMOTE="git@github.com:${GH_ORG}/${PEER}-skills.git"
PEER_ROOT="${HARNESS_SKILLS_PEER_ROOT:-$HOME/skills.peer}"

mkdir -p "$SKILLS_ROOT"

_count() { local f="$1"; [ -f "$f" ] && wc -l < "$f" || echo 0; }

sub="${1:-help}"; shift || true
case "$sub" in
  list)
    printf "%-24s %-8s %-8s %s\n" "SKILL" "SUCCESS" "FAILURE" "PATH"
    for d in "$SKILLS_ROOT"/*/; do
      [ -d "$d" ] || continue
      name=$(basename "$d")
      s=$(_count "$d/success.jsonl")
      f=$(_count "$d/failure.jsonl")
      printf "%-24s %-8s %-8s %s\n" "$name" "$s" "$f" "$d"
    done
    ;;
  new)
    [ $# -ge 1 ] || { echo "usage: harness skills new <name>" >&2; exit 2; }
    name="$1"; shift
    dir="$SKILLS_ROOT/$name"
    [ -e "$dir" ] && { echo "skills new: $dir exists" >&2; exit 1; }
    mkdir -p "$dir/success" "$dir/failure"
    touch "$dir/success/.gitkeep" "$dir/failure/.gitkeep"
    cat >"$dir/SKILL.md" <<MD
---
name: $name
description: <one-line description>
metadata:
  type: harness_skill
  tier: <low|mid|high>
---

# $name — TODO

What this skill does.

## Interface

\`\`\`sh
python3 $SKILLS_ROOT/$name/skill.py <args>
\`\`\`

## Channels

| Direction | Channel | Payload |
| --------- | ------- | ------- |

## Failure modes
MD
    cat >"$dir/skill.py" <<'PY'
#!/usr/bin/env python3
"""TODO: skill description."""
import sys

def handle(channel, payload):
    """Orchestrator entry. Called by low-ingest per matched message."""
    # TODO
    return

def main(argv):
    print("TODO: standalone mode")
    return 0

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
PY
    chmod +x "$dir/skill.py"
    echo "skills: created $dir"
    ;;
  publish)
    msg="${1:-update skills}"
    cd "$SKILLS_ROOT"
    if [ ! -d .git ]; then
      echo "skills publish: $SKILLS_ROOT is not a git repo." >&2
      echo "  init with: git -C $SKILLS_ROOT init && git -C $SKILLS_ROOT remote add origin $OWN_REMOTE" >&2
      exit 1
    fi
    git add -A
    if git diff --cached --quiet; then
      echo "skills publish: nothing to commit"; exit 0
    fi
    git commit -m "$msg"
    git push origin HEAD
    ;;
  pull)
    peer=0
    [ "${1:-}" = "--peer" ] && peer=1
    if [ "$peer" = 1 ]; then
      if [ ! -d "$PEER_ROOT/.git" ]; then
        echo "skills pull --peer: cloning $PEER_REMOTE → $PEER_ROOT"
        git clone "$PEER_REMOTE" "$PEER_ROOT"
      else
        cd "$PEER_ROOT"; git pull --ff-only
      fi
    else
      if [ ! -d "$SKILLS_ROOT/.git" ]; then
        echo "skills pull: $SKILLS_ROOT is not a git repo." >&2
        echo "  clone with: git clone $OWN_REMOTE $SKILLS_ROOT" >&2
        exit 1
      fi
      cd "$SKILLS_ROOT"; git pull --ff-only
    fi
    ;;
  peer-list)
    [ -d "$PEER_ROOT" ] || { echo "skills peer-list: $PEER_ROOT missing (run 'harness skills pull --peer')" >&2; exit 1; }
    printf "%-24s %-8s %-8s %s\n" "SKILL" "SUCCESS" "FAILURE" "PATH"
    for d in "$PEER_ROOT"/*/; do
      [ -d "$d" ] || continue
      name=$(basename "$d")
      s=$(_count "$d/success.jsonl")
      f=$(_count "$d/failure.jsonl")
      printf "%-24s %-8s %-8s %s\n" "$name" "$s" "$f" "$d"
    done
    ;;
  peer-import)
    [ $# -ge 1 ] || { echo "usage: harness skills peer-import <name>" >&2; exit 2; }
    name="$1"
    src="$PEER_ROOT/$name"
    dst="$SKILLS_ROOT/$name"
    [ -d "$src" ] || { echo "skills peer-import: $src missing" >&2; exit 1; }
    [ -e "$dst" ] && { echo "skills peer-import: $dst exists; review and merge manually" >&2; exit 1; }
    cp -r "$src" "$dst"
    # Wipe peer's outcome logs — we start our own.
    : > "$dst/success.jsonl" 2>/dev/null || true
    : > "$dst/failure.jsonl" 2>/dev/null || true
    echo "skills peer-import: imported $name from $PEER. Review and commit when satisfied."
    ;;
  status)
    cd "$SKILLS_ROOT"
    [ -d .git ] && git status || ls -la
    ;;
  version)
    # harness skills version <skill> <bump|list|rate> [args]
    [ $# -ge 2 ] || { echo "usage: harness skills version <skill> <bump|list|rate> [args]" >&2; exit 2; }
    sname="$1"; sub2="$2"; shift 2
    sdir="$SKILLS_ROOT/$sname"
    [ -d "$sdir" ] || { echo "skills version: $sdir missing" >&2; exit 1; }
    vdir="$sdir/versions"
    mkdir -p "$vdir"
    case "$sub2" in
      list)
        printf "%-8s %-16s %s\n" "VERSION" "TS" "MANIFEST"
        for d in "$vdir"/v*/; do
          [ -d "$d" ] || continue
          v=$(basename "$d")
          if [ -f "$d/manifest.json" ]; then
            ts=$(python3 -c "import json,sys; print(json.load(open(sys.argv[1])).get('ts','?'))" "$d/manifest.json" 2>/dev/null || echo "?")
          else
            ts="?"
          fi
          printf "%-8s %-16s %s\n" "$v" "$ts" "$d/manifest.json"
        done
        ;;
      bump)
        # Snapshot the current skill.py + SKILL.md into versions/v<NNN>/
        last=$(ls "$vdir" 2>/dev/null | grep -E '^v[0-9]+$' | sort -V | tail -1 || true)
        if [ -z "$last" ]; then
          next="v001"; parent="null"
        else
          n=$(printf "%d" "${last#v}")
          next=$(printf "v%03d" $((n+1)))
          parent="\"$last\""
        fi
        nd="$vdir/$next"
        mkdir -p "$nd"
        [ -f "$sdir/skill.py" ] && cp "$sdir/skill.py" "$nd/skill.py"
        [ -f "$sdir/SKILL.md" ] && cp "$sdir/SKILL.md" "$nd/SKILL.md"
        ts=$(python3 -c "import time; print(time.time())")
        cat >"$nd/manifest.json" <<JSON
{
  "skill": "$sname",
  "version": "$next",
  "ts": $ts,
  "author": {"tier": "human", "agent": "harness-skills-cli"},
  "parent_version": $parent,
  "based_on_trials": [],
  "diff_summary": "(manual bump)",
  "takeaways": [],
  "rating": null
}
JSON
        echo "skills version: created $nd"
        ;;
      rate)
        # harness skills version <skill> rate <version> --rating '<json>'
        [ $# -ge 1 ] || { echo "usage: harness skills version <skill> rate <version> --rating <json>" >&2; exit 2; }
        ver="$1"; shift
        rating_json="{}"
        while [ $# -gt 0 ]; do
          case "$1" in
            --rating) rating_json="$2"; shift 2 ;;
            *) shift ;;
          esac
        done
        m="$vdir/$ver/manifest.json"
        [ -f "$m" ] || { echo "skills version rate: $m missing" >&2; exit 1; }
        python3 - "$m" "$rating_json" <<'PY'
import json, sys
m = sys.argv[1]; rating = json.loads(sys.argv[2])
obj = json.load(open(m))
obj['rating'] = rating
json.dump(obj, open(m, 'w'), indent=2)
print(f"updated rating in {m}")
PY
        # Append a leaderboard row.
        echo "{\"version\":\"$ver\",\"rating\":$rating_json,\"ts\":$(python3 -c 'import time;print(time.time())')}" \
          >> "$sdir/leaderboard.jsonl"
        ;;
      *)
        echo "skills version: unknown sub: $sub2 (bump|list|rate)" >&2; exit 2 ;;
    esac
    ;;
  help|-h|--help|"") cat <<EOF
harness skills — manage ~/skills (bot color: $COLOR; peer: $PEER)

  harness skills list                     local skills + outcome counts
  harness skills new <name>               scaffold a new skill
  harness skills publish [<msg>]          git push own repo ($OWN_REMOTE)
  harness skills pull [--peer]            git pull own (or peer's into ~/skills.peer)
  harness skills peer-list                what's in the peer's checkout
  harness skills peer-import <name>       copy peer's skill into own tree
  harness skills status                   git status of ~/skills
  harness skills version <s> bump         snapshot current skill.py → versions/v<NNN>/
  harness skills version <s> list         list versions of <s>
  harness skills version <s> rate <v> --rating <json>
                                          attach rating to versions/<v>/manifest.json
                                          and append to leaderboard.jsonl

Env:
  HARNESS_BOT_COLOR       marswhite|marsblack  (default: marswhite)
  HARNESS_GH_ORG          GitHub org           (default: innate-inc)
  HARNESS_SKILLS_ROOT     own checkout         (default: \$HOME/skills)
  HARNESS_SKILLS_PEER_ROOT peer checkout       (default: \$HOME/skills.peer)
EOF
    [ "$sub" = help ] || [ "$sub" = "" ] || [ "$sub" = "-h" ] || [ "$sub" = "--help" ] && exit 0 || exit 2
    ;;
  *) echo "skills: unknown sub: $sub" >&2; exit 2 ;;
esac
