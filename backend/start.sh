#!/bin/sh
set -e
echo "Applying database migrations..."
alembic upgrade head
echo "Seeding reference data and demo users (idempotent)..."
python -m app.seed
echo "Starting API on :8000"
# --proxy-headers: trust X-Forwarded-For from nginx so the access log records the real client IP.
# Safe here because the backend port is not published; only nginx on the compose network can reach it.
exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips="*"
