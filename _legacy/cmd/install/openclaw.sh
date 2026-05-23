#!/usr/bin/env bash
# Install openclaw. Idempotent. Defaults to a vendored Node prefix under ~/.openclaw
# so the install matches what we observed on the reference machine.
set -euo pipefail
# shellcheck source=../../shlib/common.sh
. "$(dirname "$0")/../../shlib/common.sh"

if [ -x "$OPENCLAW_HOME/bin/openclaw" ]; then
  ok "openclaw already installed at $OPENCLAW_HOME/bin/openclaw"
  exit 0
fi
if have openclaw; then
  ok "openclaw on PATH at $(command -v openclaw)"
  exit 0
fi

CMD="${HARNESS_OPENCLAW_INSTALL_CMD:-}"
PREFIX="${HARNESS_OPENCLAW_PREFIX:-$OPENCLAW_HOME/tools/vendor}"

# If no override given, try the npm package name. Install into a vendored prefix
# so we don't pollute the system npm root.
if [ -z "$CMD" ]; then
  if ! have npm; then
    die "npm not found; install Node.js first or set HARNESS_OPENCLAW_INSTALL_CMD"
  fi
  ensure_dir "$PREFIX"
  CMD="npm install --prefix '$PREFIX' -g openclaw"
fi

info "installing openclaw: $CMD"
# shellcheck disable=SC2086
run sh -c "$CMD"

# After install, try to surface the binary under ~/.openclaw/bin
ensure_dir "$OPENCLAW_HOME/bin"
candidate=""
for p in \
    "$PREFIX/bin/openclaw" \
    "$PREFIX/lib/node_modules/openclaw/dist/entry.js" \
    "$(npm bin -g 2>/dev/null)/openclaw"; do
  [ -e "$p" ] && { candidate="$p"; break; }
done

if [ -n "$candidate" ] && [ ! -x "$OPENCLAW_HOME/bin/openclaw" ]; then
  if [[ "$candidate" == *.js ]]; then
    node_bin="$(command -v node || true)"
    [ -z "$node_bin" ] && node_bin="$PREFIX/bin/node"
    cat > "$OPENCLAW_HOME/bin/openclaw" <<EOF
#!/usr/bin/env bash
set -euo pipefail
exec "$node_bin" "$candidate" "\$@"
EOF
    chmod +x "$OPENCLAW_HOME/bin/openclaw"
  else
    ln -sf "$candidate" "$OPENCLAW_HOME/bin/openclaw"
  fi
fi

if [ -x "$OPENCLAW_HOME/bin/openclaw" ]; then
  ok "openclaw installed: $OPENCLAW_HOME/bin/openclaw"
else
  warn "could not locate openclaw binary after install — check $PREFIX"
fi
