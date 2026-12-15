"""Settings read from environment variables, or from .env in local development."""

from __future__ import annotations

from functools import lru_cache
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

    npi_api_qps: float = 2.0

    @property
    def dev_year_list(self) -> list[int]:
        return sorted({int(y) for y in self.dev_years.split(",") if y.strip()})


@lru_cache
def get_settings() -> Settings:
    return Settings()
