# shellcheck shell=bash
# Source me from ~/.zshrc / ~/.bashrc. Idempotent.

HARNESS_ROOT="${HARNESS_ROOT:-$HOME/.learning-harness}"
export HARNESS_ROOT

case ":$PATH:" in
  *":$HARNESS_ROOT/bin:"*) ;;
  *) PATH="$HARNESS_ROOT/bin:$PATH"; export PATH ;;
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
