"""Dagster definitions: `dagster dev -m mpr_pipeline.definitions` or `make ingest-dev`."""

from __future__ import annotations

import dagster as dg

from mpr_common.settings import get_settings
from mpr_pipeline.assets.ingest_cms import cms_by_provider_files, cms_by_provider_raw_table
from mpr_pipeline.assets.ingest_leie import leie_files, leie_raw_tables
from mpr_pipeline.resources import StorageResource, snowflake_resource

settings = get_settings()

ingest_job = dg.define_asset_job(
    "ingest_job",
    selection=dg.AssetSelection.groups("ingest"),
    description="Download official sources to the lake and load them into Snowflake RAW.",
)

defs = dg.Definitions(
    assets=[cms_by_provider_files, cms_by_provider_raw_table, leie_files, leie_raw_tables],
    jobs=[ingest_job],
    resources={
        "storage": StorageResource.from_settings(settings),
        "snowflake": snowflake_resource(settings),
    },
)
