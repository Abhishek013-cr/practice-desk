#!/bin/sh
# Container entry point. Migrations run first (idempotent), then the requested role.
set -e
alembic upgrade head
case "$ROLE" in
  api)    exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers ;;
  worker) exec python -m app.worker ;;
  *)      python -m app.worker &
          exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers ;;
esac
