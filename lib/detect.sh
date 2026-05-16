#!/usr/bin/env bash
# Probe for installed tools. Prints a status table; exit 0 always.
set -euo pipefail
# shellcheck source=common.sh
. "$(dirname "$0")/common.sh"

probe_claude() {
  local bin ver=""
  if have claude; then bin=$(command -v claude); else bin=""; fi
  [ -n "$bin" ] && ver=$("$bin" --version 2>/dev/null | head -n1 || true)
  if [ -n "$bin" ]; then
    printf 'claude    %sinstalled%s  %s  %s\n' "$C_GREEN" "$C_RESET" "${ver:-?}" "$bin"
  elif [ -d "$CLAUDE_HOME" ]; then
    printf 'claude    %shome-only%s  (no `claude` on PATH)  %s\n' "$C_YELLOW" "$C_RESET" "$CLAUDE_HOME"
  else
    printf 'claude    %smissing%s\n' "$C_RED" "$C_RESET"
  fi
}

probe_codex() {
  local bin ver=""
  if have codex; then bin=$(command -v codex); else bin=""; fi
  [ -n "$bin" ] && ver=$("$bin" --version 2>/dev/null | head -n1 || true)
  if [ -n "$bin" ]; then
    printf 'codex     %sinstalled%s  %s  %s\n' "$C_GREEN" "$C_RESET" "${ver:-?}" "$bin"
  elif [ -d "$CODEX_HOME" ]; then
    printf 'codex     %shome-only%s  (no `codex` on PATH)  %s\n' "$C_YELLOW" "$C_RESET" "$CODEX_HOME"
  else
    printf 'codex     %smissing%s\n' "$C_RED" "$C_RESET"
  fi
}

probe_openclaw() {
  local bin="$OPENCLAW_HOME/bin/openclaw" ver=""
  if [ ! -x "$bin" ] && have openclaw; then bin=$(command -v openclaw); fi
  if [ -x "$bin" ]; then
    ver=$("$bin" --version 2>/dev/null | head -n1 || true)
    printf 'openclaw  %sinstalled%s  %s  %s\n' "$C_GREEN" "$C_RESET" "${ver:-?}" "$bin"
  elif [ -d "$OPENCLAW_HOME" ]; then
    printf 'openclaw  %shome-only%s  (no openclaw bin)  %s\n' "$C_YELLOW" "$C_RESET" "$OPENCLAW_HOME"
  else
    printf 'openclaw  %smissing%s\n' "$C_RED" "$C_RESET"
  fi
}

probe_shell_wired() {
  local rc found=0
  for rc in "$HOME/.zshrc" "$HOME/.bashrc" "$HOME/.profile"; do
    [ -f "$rc" ] || continue
    if grep -qsF '.learning-harness/env.sh' "$rc"; then
      printf 'shell     %swired%s in %s\n' "$C_GREEN" "$C_RESET" "$rc"
      found=1
    fi
  done
  [ $found -eq 0 ] && printf 'shell     %sunwired%s (no rc sources env.sh)\n' "$C_YELLOW" "$C_RESET"
}

probe_links() {
  local pair t s d state
  for pair in \
      "skills:$CLAUDE_HOME/skills" \
      "skills:$OPENCLAW_HOME/plugin-skills/shared" \
      "agents:$OPENCLAW_HOME/agents/shared"; do
    s="${pair%%:*}"; d="${pair#*:}"
    if [ -L "$d" ]; then
      t=$(readlink "$d")
      if [ "$t" = "$HARNESS_SHARE/$s" ]; then state="${C_GREEN}linked${C_RESET}"; else state="${C_YELLOW}other -> $t${C_RESET}"; fi
    elif [ -e "$d" ]; then state="${C_YELLOW}exists (not link)${C_RESET}"
    else state="${C_DIM}absent${C_RESET}"; fi
    printf 'link      %-9s  %-50s  %s\n' "$s" "$d" "$state"
  done
}

probe_mounts() {
  bash "$HARNESS_LIB/mounts.sh" list 2>/dev/null | tail -n +1
}

probe_refs() {
  bash "$HARNESS_LIB/refs.sh" list 2>/dev/null | tail -n +1
}

main() {
  printf '%sTool status%s\n' "$C_BOLD" "$C_RESET"
  probe_claude
  probe_codex
  probe_openclaw
  echo
  printf '%sShell integration%s\n' "$C_BOLD" "$C_RESET"
  probe_shell_wired
  echo
  printf '%sShared asset links%s\n' "$C_BOLD" "$C_RESET"
  probe_links
  echo
  printf '%sLocal mounts%s\n' "$C_BOLD" "$C_RESET"
  probe_mounts
  echo
  printf '%sReference repos%s\n' "$C_BOLD" "$C_RESET"
  probe_refs
}

main "$@"
