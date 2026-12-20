# syntax=docker/dockerfile:1.7
# The API image (FastAPI + uvicorn), linux/arm64. Reads only Postgres.
# Build context: the repo root. Runs migrations (Alembic, schema app) then serves on :8000.
FROM ghcr.io/astral-sh/uv:0.12.17 AS uv

FROM python:3.12-slim-bookworm AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /app
COPY pyproject.toml uv.lock .python-version ./
COPY libs/common/pyproject.toml libs/common/pyproject.toml
COPY ml/pyproject.toml ml/pyproject.toml
COPY ai/pyproject.toml ai/pyproject.toml
COPY pipeline/pyproject.toml pipeline/pyproject.toml
COPY apps/api/pyproject.toml apps/api/pyproject.toml
COPY apps/worker/pyproject.toml apps/worker/pyproject.toml
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --package mpr-api --no-install-workspace
COPY libs/common libs/common
COPY apps/api apps/api
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --package mpr-api

FROM python:3.12-slim-bookworm
# /data: the local export volume; a new named volume takes this ownership (not root).
RUN useradd --create-home --uid 10001 app && mkdir -p /data && chown app:app /data
WORKDIR /app
COPY --from=build --chown=app:app /app /app
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1
USER app
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --retries=6 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/healthz', timeout=2)"
CMD ["sh", "-c", "python -m mpr_api.cli migrate && exec uvicorn mpr_api.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips='*'"]
