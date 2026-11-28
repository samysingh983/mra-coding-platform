FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Optional corporate CA certs (TLS-inspecting proxies). Empty folder on normal networks = no-op.
COPY certs/ /usr/local/share/ca-certificates/extra/
RUN update-ca-certificates >/dev/null 2>&1 || true
ENV PIP_CERT=/etc/ssl/certs/ca-certificates.crt

COPY backend/requirements.txt backend/requirements-dev.txt ./
# Dev deps (pytest) are baked in so `docker compose run backend pytest` works with no extra setup.
# Prod would use a separate slim target without them.
RUN pip install --no-cache-dir -r requirements.txt -r requirements-dev.txt

COPY backend/ /app/
COPY tests/ /app/tests/
COPY sample_data/ /app/sample_data/

EXPOSE 8000
CMD ["sh", "/app/start.sh"]
