# syntax=docker/dockerfile:1.7
# The job worker image, linux/arm64. Claims jobs from Postgres (SKIP LOCKED); SIGTERM finishes the
# current job, then exits. Build context: the repo root.
FROM ghcr.io/astral-sh/uv:0.12.17 AS uv

FROM python:3.12-slim-bookworm AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /app
COPY pyproject.toml uv.lock .python-version ./
COPY libs/common/pyproject.toml libs/common/pyproject.toml
COPY ml/pyproject.toml ml/pyproject.toml
COPY pipeline/pyproject.toml pipeline/pyproject.toml
COPY apps/api/pyproject.toml apps/api/pyproject.toml
COPY apps/worker/pyproject.toml apps/worker/pyproject.toml
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --package mpr-worker --no-install-workspace
COPY libs/common libs/common
COPY apps/worker apps/worker
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --package mpr-worker

FROM python:3.12-slim-bookworm
# /data: the local export volume; a new named volume takes this ownership (not root).
RUN useradd --create-home --uid 10001 app && mkdir -p /data && chown app:app /data
WORKDIR /app
COPY --from=build --chown=app:app /app /app
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1
USER app
STOPSIGNAL SIGTERM
CMD ["python", "-m", "mpr_worker.main"]
