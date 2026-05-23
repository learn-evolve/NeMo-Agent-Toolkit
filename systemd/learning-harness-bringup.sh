#!/usr/bin/env bash
# learning-harness-bringup.sh — boot-time orchestrator invoked by
# learning-harness.service (Type=oneshot). Drives the system to:
#   1. env.sh sourced
#   2. `harness up` (safe default: no motion)        — bus + listeners + agents
#   3. `harness learn start --daemon`                — 3-tier orchestrator
#   4. `harness boot-ready --timeout 120`            — block until all-green
#
# Exit-status table:
#   0 = all CONTINUOUS_SERVICES daemons fresh, bus up, BT runner idle on first
#       verbal task (the "online + waiting" target state).
#   1 = `harness up` or `harness learn start` returned non-zero (partial bring-up).
#   2 = boot-ready timed out (some daemon never reported healthy in 120s).
#   3 = systemd preconditions missing (env.sh not found, harness CLI missing).
#
# Idempotent: re-running on an already-up system reports "already running" and
# exits 0 (every step is itself idempotent — `harness up` no-ops when the
# components are alive; `harness learn start` exits 1 with "already running"
# which this script treats as success).
#
# Output: redirected to /var/log/learning-harness-bringup.log; falls back to
# $HOME/.learning-harness/state/logs/boot.log if /var/log is unwritable.
set -uo pipefail

HARNESS_ROOT="${HARNESS_ROOT:-/home/jetson1/.learning-harness}"
ENV_SH="$HARNESS_ROOT/env.sh"
HARNESS_BIN="$HARNESS_ROOT/bin/harness"

# ---- log redirection -----------------------------------------------------
PRIMARY_LOG="/var/log/learning-harness-bringup.log"
FALLBACK_LOG="$HARNESS_ROOT/state/logs/boot.log"
LOG_FILE=""
if : >>"$PRIMARY_LOG" 2>/dev/null; then
  LOG_FILE="$PRIMARY_LOG"
else
  mkdir -p "$(dirname "$FALLBACK_LOG")" 2>/dev/null || true
  if : >>"$FALLBACK_LOG" 2>/dev/null; then
    LOG_FILE="$FALLBACK_LOG"
  fi
fi
if [ -n "$LOG_FILE" ]; then
  # Send stdout+stderr both to the log file and (for journalctl visibility)
  # to the original fds via tee.
  exec > >(tee -a "$LOG_FILE") 2>&1
fi

_ts() { date -u +%Y-%m-%dT%H:%M:%SZ; }
_log() { printf '[%s] [bringup] %s\n' "$(_ts)" "$*"; }
_die() { _log "FATAL: $*"; exit "${2:-3}"; }

_log "=== learning-harness bringup starting (pid=$$) ==="
_log "HARNESS_ROOT=$HARNESS_ROOT"
_log "log file: ${LOG_FILE:-<stdout-only>}"

# ---- step 0: preconditions ----------------------------------------------
[ -f "$ENV_SH" ]      || _die "env.sh not found at $ENV_SH" 3
[ -x "$HARNESS_BIN" ] || _die "harness CLI not executable at $HARNESS_BIN" 3

# shellcheck disable=SC1090
. "$ENV_SH"
_log "env.sh sourced; PATH includes $HARNESS_ROOT/bin"

# ---- step 1: harness up --------------------------------------------------
UP_FLAGS=()
if [ "${HARNESS_BOOT_AUTOSTART_MOTION:-0}" = "1" ]; then
  _log "HARNESS_BOOT_AUTOSTART_MOTION=1 → adding --with-motion"
  UP_FLAGS+=(--with-motion)
else
  _log "motion autostart OFF (safe default; operator must run 'harness up --with-motion' after e-stop reset)"
fi

_log "step 1/3: harness up ${UP_FLAGS[*]:-}"
if "$HARNESS_BIN" up "${UP_FLAGS[@]}"; then
  _log "harness up: ok"
else
  rc=$?
  _log "harness up: returned $rc (partial bring-up; continuing to learn + boot-ready)"
  # Don't bail yet — boot-ready will tell us truthfully which services are up.
  UP_PARTIAL=1
fi

# ---- step 2: harness learn start (3-tier orchestrator) -------------------
_log "step 2/3: harness learn start --daemon"
LEARN_OUT=$("$HARNESS_BIN" learn start --daemon 2>&1)
LEARN_RC=$?
printf '%s\n' "$LEARN_OUT"
if [ "$LEARN_RC" -eq 0 ]; then
  _log "learn start: ok"
elif printf '%s' "$LEARN_OUT" | grep -qi 'already running'; then
  _log "learn start: already running (idempotent — treating as success)"
else
  _log "learn start: returned $LEARN_RC (continuing; boot-ready will verify)"
fi

# ---- step 3: harness boot-ready (block until all green or timeout) ------
TIMEOUT="${HARNESS_BOOT_READY_TIMEOUT:-120}"
_log "step 3/3: harness boot-ready --timeout $TIMEOUT"
if "$HARNESS_BIN" boot-ready --timeout "$TIMEOUT"; then
  _log "boot-ready: ALL GREEN — harness online + waiting on first verbal task"
  _log "=== bringup complete (exit 0) ==="
  exit 0
fi
BR_RC=$?

# boot-ready exit codes: 0=all-green, 1=partial, 2=timeout (see bin/harness).
case "$BR_RC" in
  2)
    _log "boot-ready: TIMEOUT after ${TIMEOUT}s — some daemon never reported healthy"
    _log "=== bringup failed (exit 2) ==="
    exit 2
    ;;
  *)
    _log "boot-ready: returned $BR_RC (partial bring-up)"
    _log "=== bringup failed (exit 1) ==="
    exit 1
    ;;
esac
