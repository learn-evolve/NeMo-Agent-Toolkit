#!/usr/bin/env bash
# ollama.sh — manage the Ollama Docker container declared in
# innate-os/docker-compose.ollama.yml. Per planning/80-cloud-refactor.md §12.4.
set -euo pipefail
# shellcheck source=../../shlib/common.sh
. "$(dirname "$0")/../../shlib/common.sh"

COMPOSE_DIR="${HOME}/innate-os"
COMPOSE_FILE="$COMPOSE_DIR/docker-compose.ollama.yml"

usage() {
  cat >&2 <<'EOF'
harness ollama <subcommand>

  up                       docker compose up -d the Ollama service
  down                     stop + remove the container (volume preserved)
  status                   show container + model list
  pull <model>             ollama pull <model> inside the container
  shell                    exec into the container (bash)
  logs                     tail container logs
  url                      print the host-side URL the harness will use
EOF
}

dc() {
  if ! have docker; then die "docker not installed"; fi
  [ -f "$COMPOSE_FILE" ] || die "compose file missing: $COMPOSE_FILE"
  ( cd "$COMPOSE_DIR" && docker compose -f docker-compose.ollama.yml "$@" )
}

case "${1:-}" in
  up)      dc up -d ;;
  down)    dc down ;;
  status)
    if have docker && docker ps --format '{{.Names}}' | grep -q '^ollama$'; then
      ok "ollama container running"
      docker exec ollama ollama list 2>/dev/null || warn "container up but model list failed"
    else
      warn "ollama container not running (try: harness ollama up)"
    fi
    ;;
  pull)
    shift
    [ -n "${1:-}" ] || die "usage: harness ollama pull <model>"
    docker exec -it ollama ollama pull "$1"
    ;;
  shell)   docker exec -it ollama bash ;;
  logs)    docker logs -f --tail 100 ollama ;;
  url)
    : "${HARNESS_OLLAMA_URL:=http://127.0.0.1:11434}"
    echo "$HARNESS_OLLAMA_URL"
    ;;
  -h|--help|help|"") usage ;;
  *) usage; exit 2 ;;
esac
