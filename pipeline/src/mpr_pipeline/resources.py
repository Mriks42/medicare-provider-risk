"""Dagster resources built from settings (.env locally, environment variables and secrets in AWS)."""

import dagster as dg
from dagster_snowflake import SnowflakeResource

from mpr_common.settings import Settings
from mpr_common.storage import Storage, build_storage


class StorageResource(dg.ConfigurableResource):
    """Local folder or S3 lake bucket, depending on `backend`."""

    backend: str = "local"
    local_data_dir: str = "./data"
    lake_bucket: str = ""
    aws_profile: str = ""
    aws_region: str = "us-east-2"

    @classmethod
    def from_settings(cls, settings: Settings) -> "StorageResource":
        return cls(
            backend=settings.storage_backend,
            local_data_dir=settings.local_data_dir,
            lake_bucket=settings.lake_bucket,
            aws_profile=settings.aws_profile or "",
            aws_region=settings.aws_region,
        )

    def get(self) -> Storage:
        return build_storage(
            Settings(
                storage_backend=self.backend,  # type: ignore[arg-type]
                local_data_dir=self.local_data_dir,
                lake_bucket=self.lake_bucket,
                aws_profile=self.aws_profile or None,
                aws_region=self.aws_region,
            )
        )


def snowflake_resource(settings: Settings) -> SnowflakeResource:
    """Pipeline service user with key-pair auth. Never ACCOUNTADMIN."""
    return SnowflakeResource(
        account=settings.snowflake_account,
        user=settings.snowflake_pipeline_user,
        private_key_path=settings.snowflake_pipeline_private_key_path,
        private_key_password=settings.snowflake_pipeline_private_key_passphrase or None,
        role=settings.snowflake_pipeline_role,
        warehouse=settings.snowflake_pipeline_warehouse,
        database=settings.snowflake_database,
    )
