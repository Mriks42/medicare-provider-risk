"""Settings read from environment variables, or from .env in local development."""

from __future__ import annotations

import os
import tempfile
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    env: str = "local"
    storage_backend: Literal["local", "s3"] = "local"
    local_data_dir: str = "./data"
    dev_years: str = "2021,2022,2023"
    http_user_agent: str = "medicare-provider-risk/0.1"

    aws_profile: str | None = None
    aws_region: str = "us-east-2"
    lake_bucket: str = ""

    snowflake_account: str = ""
    snowflake_database: str = "MPR"
    snowflake_pipeline_user: str = "MPR_PIPELINE_SVC"
    snowflake_pipeline_role: str = "PIPELINE_ROLE"
    snowflake_pipeline_warehouse: str = "MPR_PIPELINE_WH"
    snowflake_pipeline_private_key_path: str = "./keys/mpr_pipeline_svc.p8"
    snowflake_pipeline_private_key_passphrase: str = ""
    # Read-only role for the serving export (SELECT on MPR.SERVING only).
    snowflake_export_role: str = "APP_EXPORT"

    npi_api_qps: float = 2.0

    # Postgres serving database. Empty host = no Postgres (the export then stops at S3).
    postgres_host: str = ""
    postgres_port: int = 5432
    postgres_db: str = "mpr"
    postgres_user: str = "mpr"
    postgres_password: str = ""
    postgres_sslmode: str = "prefer"

    # MLflow tracking database (SQLite). Locally it is mlruns/mlflow.db; the copy in the lake at
    # mlflow/tracking/mlflow.db is what the Fargate task reads.
    mlflow_tracking_db: str = "mlruns/mlflow.db"

    # Set in the container image and the task definition; recorded with every run.
    image_tag: str = ""
    git_sha: str = ""

    # API (M6). JWT_SECRET signs investigator logins; never commit it (.env / Secrets Manager).
    jwt_secret: str = ""
    jwt_expires_minutes: int = 60
    # Privacy-safe demo mode for screenshots and public demos: names, NPIs, cities and ZIPs are
    # replaced by stable pseudonyms in every API response. Off for real investigators.
    mask_provider_names: bool = False
    # Rows an investigator may export in one CSV job.
    export_max_rows: int = 50_000
    # Interactive API docs at /api/docs (off in AWS).
    api_docs: bool = True

    # Worker (M6)
    worker_poll_seconds: float = 2.0
    worker_job_timeout_seconds: int = 900

    # AI features (M7). Empty key: AI features are hidden and the rest of the app works.
    # Only the worker holds the key; the API learns which AI jobs exist from worker heartbeats.
    anthropic_api_key: str = ""
    llm_model: str = "claude-haiku-5-5"
    # Thinking effort for the SQL and brief calls (low | medium | high); answers always use low.
    llm_effort: str = "medium"
    # Same model for passages (pipeline) and questions (worker). Changing it means re-embedding:
    # the guidance asset notices the model change and rebuilds the vectors.
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"

    # "Ask the data": read-only Snowflake user, allow-listed views in MPR.AGENT only.
    snowflake_agent_user: str = "MPR_AGENT_SVC"
    snowflake_agent_role: str = "AGENT_READER"
    snowflake_agent_warehouse: str = "MPR_AGENT_WH"
    snowflake_agent_private_key_path: str = "./keys/mpr_agent_svc.p8"
    snowflake_agent_private_key_passphrase: str = ""
    ask_row_limit: int = 500
    ask_timeout_seconds: int = 30
    # Rows of the result the LLM sees when it writes the answer (the investigator sees all).
    ask_answer_rows: int = 50
    # Cost guard: AI jobs (questions + briefs) one investigator may start per 24 hours.
    ai_daily_jobs_per_user: int = 100

    @property
    def ai_enabled(self) -> bool:
        return bool(self.anthropic_api_key.strip())

    @property
    def dev_year_list(self) -> list[int]:
        return sorted({int(y) for y in self.dev_years.split(",") if y.strip()})


@lru_cache
def get_settings() -> Settings:
    return Settings()


KEY_ENV = "SNOWFLAKE_PIPELINE_PRIVATE_KEY"


def materialize_private_key() -> Path | None:
    """In AWS the pipeline's Snowflake key arrives as an environment variable (an ECS secret from
    Secrets Manager). Write it to a 0600 file in a private temp folder, point every consumer at
    that file (Snowflake connector, Dagster resource, dbt), and remove the variable so child
    processes don't inherit it. Locally the variable is unset and the key file from .env is used.
    """
    pem = os.environ.pop(KEY_ENV, "")
    if not pem.strip():
        return None
    folder = Path(tempfile.gettempdir()) / "mpr-keys"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder / "pipeline.p8"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(pem.strip() + "\n")
    os.environ["SNOWFLAKE_PIPELINE_PRIVATE_KEY_PATH"] = str(path)
    os.environ["DBT_SNOWFLAKE_PRIVATE_KEY_PATH"] = str(path)
    get_settings.cache_clear()
    return path
