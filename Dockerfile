# syntax=docker/dockerfile:1

# --- Stage 1: build runtime Python dependencies ---
FROM python:3.13-slim AS prod-builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /build
COPY requirements-prod.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements-prod.txt

# --- Stage 2: shared minimal runtime base ---
FROM python:3.13-slim AS runtime-base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/usr/local/bin:${PATH}"

WORKDIR /app

RUN useradd --create-home --shell /bin/bash appuser

COPY --from=prod-builder /install /usr/local
COPY --chown=appuser:appuser app ./app
COPY --chown=appuser:appuser alembic ./alembic
COPY --chown=appuser:appuser alembic.ini ./alembic.ini

USER appuser

EXPOSE 8000

# --- Stage 3: development image with test/lint tooling and reload ---
FROM runtime-base AS dev

USER root
COPY requirements-prod.txt requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
USER appuser

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--reload"]

# --- Stage 4: production runtime image (must stay LAST so it is the default build stage) ---
FROM runtime-base AS production

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import os, urllib.request; port = os.environ.get('PORT', '8000'); urllib.request.urlopen(f'http://127.0.0.1:{port}/health', timeout=3)"

# Use exec so uvicorn replaces sh as PID 1 and receives SIGTERM directly for graceful shutdown.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers ${UVICORN_WORKERS:-1} --proxy-headers"]
