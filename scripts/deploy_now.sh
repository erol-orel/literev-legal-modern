#!/usr/bin/env bash
#
# deploy_now.sh — ship the latest commit of a branch to a server that runs the
# app from its Docker images (docs/deployment-hetzner.md, Phase 10).
#
# The code and the frontend build are baked into the `literev` image
# (containers/literev/Dockerfile), so a deploy rebuilds the images; restarting
# a container would keep the old code. In order, it:
#
#   1. fast-forwards the checkout to origin/$BRANCH;
#   2. dumps every Postgres database (pg_dumpall) into $DUMP_DIR;
#   3. tags the running images `rollback-<old sha>`;
#   4. builds the app and Celery images in production mode (ENV=prod, whatever
#      .env says: the image then holds no development tools);
#   5. recreates the app and Celery containers, applies the migrations in the
#      new image and waits until the app answers /status/;
#   6. keeps the $KEEP_ROLLBACKS newest rollback images and removes older ones.
#
# Run it on the server from the repo checkout. The compose files are
# containers/compose.base.yaml plus the server's own override ($COMPOSE_OVERRIDE,
# kept outside the repo: domain, memory caps, reverse proxy).
#
# Usage:
#   COMPOSE_OVERRIDE=~/deploy/compose.vm.yaml ./scripts/deploy_now.sh
#   BRANCH=some-branch ... ./scripts/deploy_now.sh
#   ./scripts/deploy_now.sh --skip-dump     # no database dump first
#
# Environment:
#   COMPOSE_OVERRIDE  server override file (required)
#   COMPOSE_PROJECT   compose project name (default literev-legal)
#   DOCKER            docker command (default "docker"; e.g. "sudo -n docker")
#   BRANCH            branch to deploy (default main)
#   DUMP_DIR          where the database dump goes (default ~/backups)
#   KEEP_ROLLBACKS    rollback images kept per service (default 3)
#
# Rollback: `$DOCKER tag <project>-literev:rollback-<sha> <project>-literev:latest`
# (same for -literev-celery), then `up -d --no-deps literev literev-celery`.
# Migrations are not reversed: restore the dump if a migration must be undone.
#
set -euo pipefail

BRANCH="${BRANCH:-main}"
COMPOSE_PROJECT="${COMPOSE_PROJECT:-literev-legal}"
DOCKER="${DOCKER:-docker}"
DUMP_DIR="${DUMP_DIR:-$HOME/backups}"
KEEP_ROLLBACKS="${KEEP_ROLLBACKS:-3}"
SERVICES=(literev literev-celery)
SKIP_DUMP=0
for arg in "$@"; do
  case "$arg" in
    --skip-dump) SKIP_DUMP=1 ;;
    *) echo "Unknown option: $arg" >&2; exit 2 ;;
  esac
done

if [[ -z "${COMPOSE_OVERRIDE:-}" || ! -f "${COMPOSE_OVERRIDE}" ]]; then
  echo "Set COMPOSE_OVERRIDE to the server's compose override file." >&2
  exit 2
fi

# Repo root (this script lives in scripts/).
cd "$(cd "$(dirname "${BASH_SOURCE:-$0}")" && pwd)/.."

step() { printf '\n==> %s\n' "$1"; }
compose() {
  # shellcheck disable=SC2086 # DOCKER may hold "sudo -n docker".
  $DOCKER compose -p "$COMPOSE_PROJECT" --env-file .env \
    -f containers/compose.base.yaml -f "$COMPOSE_OVERRIDE" "$@"
}

step "Fetching origin/$BRANCH"
OLD_SHA="$(git rev-parse --short HEAD)"
git fetch -q origin "$BRANCH"
git checkout -q "$BRANCH"
git merge --ff-only "origin/$BRANCH"
NEW_SHA="$(git rev-parse --short HEAD)"
git --no-pager log --oneline "$OLD_SHA..$NEW_SHA" | sed 's/^/    /'

if [[ "$SKIP_DUMP" -eq 0 ]]; then
  step "Dumping the databases"
  mkdir -p "$DUMP_DIR"
  DUMP="$DUMP_DIR/pg_dumpall-$(date -u +%Y%m%d-%H%M%S)-pre-$NEW_SHA.sql"
  compose exec -T literev-postgres sh -c \
    'pg_dumpall -h 127.0.0.1 -p "$POSTGRES_PORT" -U "$POSTGRES_USER"' >"$DUMP"
  test -s "$DUMP"
  ls -la "$DUMP"
fi

step "Tagging the running images rollback-$OLD_SHA"
for service in "${SERVICES[@]}"; do
  image="$COMPOSE_PROJECT-$service"
  if $DOCKER image inspect "$image:latest" >/dev/null 2>&1; then
    $DOCKER tag "$image:latest" "$image:rollback-$OLD_SHA"
  fi
done

step "Building the images (ENV=prod)"
compose build --build-arg ENV=prod "${SERVICES[@]}"

step "Recreating the app and Celery"
compose up -d --no-deps "${SERVICES[@]}"

step "Applying the migrations"
for attempt in $(seq 1 30); do
  if compose exec -T literev true 2>/dev/null; then break; fi
  sleep 2
done
compose exec -T literev python manage.py migrate --noinput

step "Waiting for /status/"
for attempt in $(seq 1 30); do
  if compose exec -T literev sh -c \
    'curl -fsS "http://localhost:${DJANGO_PORT:-8000}/status/"' >/dev/null 2>&1; then
    echo "Deployed $NEW_SHA: the app is healthy."
    break
  fi
  if [[ "$attempt" -eq 30 ]]; then
    echo "The app did not answer /status/ after ~2 minutes." >&2
    echo "Logs: $DOCKER compose -p $COMPOSE_PROJECT logs --tail 100 literev" >&2
    exit 1
  fi
  sleep 4
done

step "Keeping the $KEEP_ROLLBACKS newest rollback images"
for service in "${SERVICES[@]}"; do
  image="$COMPOSE_PROJECT-$service"
  $DOCKER images "$image" --format '{{.CreatedAt}}|{{.Tag}}' \
    | grep '|rollback-' | sort -r | tail -n +"$((KEEP_ROLLBACKS + 1))" \
    | cut -d'|' -f2 | while read -r tag; do
      $DOCKER rmi "$image:$tag" >/dev/null || true
    done
done
df -h / | tail -1
