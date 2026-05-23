# shellcheck shell=bash
# Source me from ~/.zshrc / ~/.bashrc. Idempotent.

# The harness lives at $HOME/.learning-harness with this layout:
#   bin/       — CLIs (harness, llm-shim, hf_push.py, test-cycle)
#   shlib/     — sourced bash helpers (common.sh, shell.sh)
#   cmd/       — subcommand dispatchers (install/, learn/, refs/, stack/)
#   pylib/     — python package on PYTHONPATH (harness.{narration,validators,…})
#   contracts/ — bus schemas + YAML (events, routes, channels, *.schema.json)
#   oe/ — harness-authored OpenEvolve programs (plan/, stuck/)
#   vendor/    — vendored upstream clones (openevolve, act, graspgen, …)
#   state/     — runtime state (logs, snapshots, secrets, agents pids)
#   runs/      — per-trial outputs (gitignored)
HARNESS_ROOT="${HARNESS_ROOT:-$HOME/.learning-harness}"
HARNESS_SKILLS_ROOT="${HARNESS_SKILLS_ROOT:-$HOME/skills}"
HARNESS_AGENTS_ROOT="${HARNESS_AGENTS_ROOT:-$HOME/agents}"
HARNESS_SKILLS_PEER_ROOT="${HARNESS_SKILLS_PEER_ROOT:-$HOME/skills.peer}"
HARNESS_AGENTS_PEER_ROOT="${HARNESS_AGENTS_PEER_ROOT:-$HOME/agents.peer}"
HARNESS_BOT_COLOR="${HARNESS_BOT_COLOR:-marswhite}"
HARNESS_OE_API_BASE="${HARNESS_OE_API_BASE:-http://127.0.0.1:11437/v1}"
export HARNESS_ROOT HARNESS_SKILLS_ROOT HARNESS_AGENTS_ROOT \
       HARNESS_SKILLS_PEER_ROOT HARNESS_AGENTS_PEER_ROOT HARNESS_BOT_COLOR \
       HARNESS_OE_API_BASE

case ":$PATH:" in
  *":$HARNESS_ROOT/bin:"*) ;;
  *) PATH="$HARNESS_ROOT/bin:$PATH"; export PATH ;;
esac

# Expose pylib/harness (Narration, validators, …) to all skills and agents.
# Each skill.py/agent.py also has a sys.path shim at the top, so this only
# matters for naked `python3 -c "import harness"`.
HARNESS_PY_LIB="$HARNESS_ROOT/pylib"
case ":${PYTHONPATH:-}:" in
  *":$HARNESS_PY_LIB:"*) ;;
  *) PYTHONPATH="$HARNESS_PY_LIB${PYTHONPATH:+:$PYTHONPATH}"; export PYTHONPATH ;;
esac

# If openclaw was installed into a vendored prefix, surface its bin too.
if [ -d "$HOME/.openclaw/bin" ]; then
  case ":$PATH:" in
    *":$HOME/.openclaw/bin:"*) ;;
    *) PATH="$HOME/.openclaw/bin:$PATH"; export PATH ;;
  esac
fi

# Load .env (key=value pairs only; no eval of arbitrary shell).
if [ -f "$HARNESS_ROOT/.env" ]; then
  set -a
  # shellcheck disable=SC1091
  . "$HARNESS_ROOT/.env"
  set +a
fi
