# syntax=docker/dockerfile:1.7
# The job worker image, linux/arm64. Claims jobs from Postgres (SKIP LOCKED); SIGTERM finishes the
# current job, then exits. Build context: the repo root.
# M7: also runs the AI jobs (Ask the data, briefs): mpr_ai with CPU-only torch, the embedding model
# baked in, and the agent views' docs (the allow-list). No keys in the image: ANTHROPIC_API_KEY and
# the Snowflake agent key arrive at run time (Compose secret locally, Secrets Manager in AWS).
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
    uv sync --frozen --no-dev --package mpr-worker --no-install-workspace
COPY libs/common libs/common
COPY ai ai
COPY apps/worker apps/worker
COPY dbt/models/agent/_agent.yml dbt/models/agent/_agent.yml
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --package mpr-worker
# The sentence-transformers model for embeddings, baked in: no download at run time.
ARG EMBEDDING_MODEL=sentence-transformers/all-MiniLM-L6-v2
RUN HF_HOME=/app/models /app/.venv/bin/python -c \
    "from sentence_transformers import SentenceTransformer as S; S('${EMBEDDING_MODEL}', device='cpu')"

FROM python:3.12-slim-bookworm
# /data: the local export volume; a new named volume takes this ownership (not root).
RUN useradd --create-home --uid 10001 app && mkdir -p /data && chown app:app /data
WORKDIR /app
COPY --from=build --chown=app:app /app /app
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    HF_HOME=/app/models \
    HF_HUB_OFFLINE=1 \
    TOKENIZERS_PARALLELISM=false \
    AGENT_SCHEMA_FILE=/app/dbt/models/agent/_agent.yml
USER app
STOPSIGNAL SIGTERM
CMD ["python", "-m", "mpr_worker.main"]
