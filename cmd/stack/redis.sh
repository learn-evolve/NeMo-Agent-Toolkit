#!/usr/bin/env bash
# redis.sh — manage the Redis Docker container declared in
# innate-os/docker-compose.redis.yml. Mirrors ollama.sh style.
set -euo pipefail
# shellcheck source=../../shlib/common.sh
. "$(dirname "$0")/../../shlib/common.sh"

COMPOSE_DIR="${HOME}/innate-os"
COMPOSE_FILE="$COMPOSE_DIR/docker-compose.redis.yml"
CONTAINER_NAME="harness-redis"

usage() {
  cat >&2 <<'EOF'
harness redis <subcommand>

  up                       docker compose up -d the Redis service
  down                     stop + remove the container (volume preserved)
  status                   show container state + PING result
  ping                     redis-cli PING inside the container
  shell                    exec into the container (redis-cli)
  logs                     tail container logs
  url                      print the host-side URL the harness uses
EOF
}

dc() {
  if ! have docker; then die "docker not installed"; fi
  [ -f "$COMPOSE_FILE" ] || die "compose file missing: $COMPOSE_FILE"
  ( cd "$COMPOSE_DIR" && docker compose -f docker-compose.redis.yml "$@" )
}

is_running() {
  have docker || return 1
  docker ps --format '{{.Names}}' 2>/dev/null | grep -q "^${CONTAINER_NAME}\$"
}

case "${1:-}" in
  up)
    if is_running; then
      ok "redis already running (no-op)"
    else
      dc up -d
    fi
    ;;
  down)
    if is_running; then
      dc down
    else
      warn "redis container not running (no-op)"
    fi
    ;;
  status)
    if is_running; then
      ok "redis container running"
      docker exec "$CONTAINER_NAME" redis-cli ping 2>/dev/null \
        || warn "container up but PING failed"
    else
      warn "redis container not running (try: harness redis up)"
    fi
    ;;
  ping)
    is_running || die "redis container not running"
    docker exec "$CONTAINER_NAME" redis-cli ping
    ;;
  shell)
    is_running || die "redis container not running"
    docker exec -it "$CONTAINER_NAME" redis-cli
    ;;
  logs)
    docker logs -f --tail 100 "$CONTAINER_NAME"
    ;;
  url)
    : "${HARNESS_REDIS_URL:=redis://127.0.0.1:6379/0}"
    echo "$HARNESS_REDIS_URL"
    ;;
  -h|--help|help|"") usage ;;
  *) usage; exit 2 ;;
esac
