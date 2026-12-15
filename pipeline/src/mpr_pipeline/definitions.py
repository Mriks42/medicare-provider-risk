"""Dagster definitions: `dagster dev -m mpr_pipeline.definitions`, `make ingest-dev`, `make clean-dev`."""

from __future__ import annotations

import dagster as dg
from dagster_dbt import DbtCliResource

from mpr_common.settings import get_settings
from mpr_pipeline.resources import StorageResource, export_dbt_env, snowflake_resource

settings = get_settings()
export_dbt_env(settings)

# Imported after export_dbt_env: loading the dbt project may run `dbt parse` in `dagster dev`.
from mpr_pipeline.assets.dbt import dbt_project, mpr_dbt_assets  # noqa: E402
from mpr_pipeline.assets.ingest_cms import (  # noqa: E402
    cms_by_provider_files,
    cms_by_provider_raw_table,
)
from mpr_pipeline.assets.ingest_leie import leie_files, leie_raw_tables  # noqa: E402
from mpr_pipeline.assets.npi_matching import npi_matching  # noqa: E402

ingest_job = dg.define_asset_job(
    "ingest_job",
    selection=dg.AssetSelection.groups("ingest"),
    description="Download official sources to the lake and load them into Snowflake RAW.",
)

clean_job = dg.define_asset_job(
    "clean_job",
    selection=dg.AssetSelection.groups("reference", "staging", "clean"),
    description=(
        "dbt clean layer, then LEIE -> NPI matching (NPI Registry API, cached), then the dbt "
        "models that use the matches."
    ),
)

features_job = dg.define_asset_job(
    "features_job",
    selection=dg.AssetSelection.groups("features"),
    description="dbt features and labels per provider-year, with the no-leakage tests.",
)

defs = dg.Definitions(
    assets=[
        cms_by_provider_files,
        cms_by_provider_raw_table,
        leie_files,
        leie_raw_tables,
        mpr_dbt_assets,
        npi_matching,
    ],
    jobs=[ingest_job, clean_job, features_job],
    resources={
        "storage": StorageResource.from_settings(settings),
        "snowflake": snowflake_resource(settings),
        "dbt": DbtCliResource(project_dir=dbt_project),
    },
)
