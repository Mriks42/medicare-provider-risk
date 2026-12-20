# syntax=docker/dockerfile:1.7
# The pipeline image: Dagster + dbt + the scoring code, run as an ECS Fargate task (linux/arm64).
#
#   make pipeline-image          build, tagged with the git commit
#   make pipeline-run-local      run it on the laptop against Snowflake and the lake
#
# Build context: the repo root (see .dockerignore: no keys, .env, data or state get in).
# No secrets at build time or in the image: the Snowflake key arrives at run time as the ECS
# secret SNOWFLAKE_PIPELINE_PRIVATE_KEY, AWS access comes from the task role.

FROM ghcr.io/astral-sh/uv:0.12.17 AS uv

FROM python:3.12-slim-bookworm AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /app

# Third-party dependencies first: this layer is reused until uv.lock changes.
COPY pyproject.toml uv.lock .python-version ./
COPY libs/common/pyproject.toml libs/common/pyproject.toml
COPY ml/pyproject.toml ml/pyproject.toml
COPY ai/pyproject.toml ai/pyproject.toml
COPY pipeline/pyproject.toml pipeline/pyproject.toml
COPY apps/api/pyproject.toml apps/api/pyproject.toml
COPY apps/worker/pyproject.toml apps/worker/pyproject.toml
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --package mpr-pipeline --no-install-workspace

COPY libs/common libs/common
COPY ml ml
COPY ai ai
COPY pipeline pipeline
COPY dbt dbt
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --package mpr-pipeline

# The sentence-transformers model for embeddings, baked in: no download at run time.
ARG EMBEDDING_MODEL=sentence-transformers/all-MiniLM-L6-v2
RUN HF_HOME=/app/models /app/.venv/bin/python -c \
    "from sentence_transformers import SentenceTransformer as S; S('${EMBEDDING_MODEL}', device='cpu')"

# Dagster reads dbt/target/manifest.json. Parsing needs no connection; the dummy values only
# satisfy env_var() in profiles.yml.
RUN cd dbt \
    && SNOWFLAKE_ACCOUNT=parse-only DBT_SNOWFLAKE_PRIVATE_KEY_PATH=/dev/null \
       /app/.venv/bin/dbt parse --target snowflake --profiles-dir . --quiet \
    && rm -rf logs target/*.msgpack

FROM python:3.12-slim-bookworm
# libgomp: LightGBM's OpenMP runtime
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 app
WORKDIR /app
COPY --from=build --chown=app:app /app /app

ARG GIT_SHA=unknown
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    ENV=aws \
    STORAGE_BACKEND=s3 \
    DBT_PROJECT_DIR=/app/dbt \
    DAGSTER_HOME=/tmp/dagster_home \
    MLFLOW_TRACKING_DB=/tmp/mlflow/mlflow.db \
    MPR_ML_CACHE=/tmp/ml_cache \
    HF_HOME=/app/models \
    HF_HUB_OFFLINE=1 \
    TOKENIZERS_PARALLELISM=false \
    GIT_SHA=$GIT_SHA \
    IMAGE_TAG=$GIT_SHA

USER app
ENTRYPOINT ["python", "-m", "mpr_pipeline.run"]
CMD ["monthly_job"]
