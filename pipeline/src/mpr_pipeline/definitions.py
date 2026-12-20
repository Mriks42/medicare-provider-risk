"""Dagster definitions: `dagster dev -m mpr_pipeline.definitions`, and the jobs behind the make targets.

Jobs
  ingest_job      official sources -> lake -> Snowflake RAW
  clean_job       dbt clean layer, NPI matching, dbt models that use the matches
  features_job    dbt features and labels, with the no-leakage tests
  scoring_job     batch scoring with the champion + feature drift
  monitoring_job  source freshness + live check
  export_job      dbt serving layer -> lake Parquet -> Postgres
  guidance_job    OIG guidance documents -> lake -> passages + vectors (M7), the agent views
  monthly_job     all of the above, in dependency order (what EventBridge runs in AWS)

Schedule: monthly_refresh runs monthly_job on the 12th at 09:00 UTC, after OIG posts the LEIE
file (around the 10th). In AWS the EventBridge rule with the same cron starts the Fargate task;
the Dagster schedule is for a laptop running `dagster dev` and is off by default, so the two never
run the same month twice. Every monthly run also checks the CMS catalog for a new billing year
(cms_by_provider_files with all_years) and loads it if one appeared.
"""

from __future__ import annotations

import dagster as dg
from dagster_dbt import DbtCliResource

from mpr_common.settings import get_settings, materialize_private_key
from mpr_pipeline.resources import (
    StorageResource,
    export_dbt_env,
    snowflake_export_resource,
    snowflake_resource,
)

materialize_private_key()
settings = get_settings()
export_dbt_env(settings)

# Imported after export_dbt_env: loading the dbt project may run `dbt parse` in `dagster dev`.
from mpr_pipeline.assets.dbt import dbt_project, mpr_dbt_assets  # noqa: E402
from mpr_pipeline.assets.export import postgres_serving, serving_export  # noqa: E402
from mpr_pipeline.assets.guidance import guidance_docs  # noqa: E402
from mpr_pipeline.assets.ingest_cms import (  # noqa: E402
    cms_by_provider_files,
    cms_by_provider_raw_table,
)
from mpr_pipeline.assets.ingest_leie import leie_files, leie_raw_tables  # noqa: E402
from mpr_pipeline.assets.monitoring import live_check, source_freshness  # noqa: E402
from mpr_pipeline.assets.npi_matching import npi_matching  # noqa: E402
from mpr_pipeline.assets.scoring import provider_scoring  # noqa: E402

MONTHLY_CRON = "0 9 12 * *"
ALL_YEARS = {"ops": {"cms_by_provider_files": {"config": {"all_years": True}}}}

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

scoring_job = dg.define_asset_job(
    "scoring_job",
    selection=dg.AssetSelection.groups("scoring"),
    description="Batch scoring with mpr-fraud-risk@champion, and feature drift.",
)

monitoring_job = dg.define_asset_job(
    "monitoring_job",
    selection=dg.AssetSelection.groups("monitoring"),
    description="Data freshness per source and the live check.",
)

export_job = dg.define_asset_job(
    "export_job",
    selection=dg.AssetSelection.groups("serving", "export"),
    description="dbt serving tables -> lake Parquet (serving/) -> Postgres.",
)

guidance_job = dg.define_asset_job(
    "guidance_job",
    selection=dg.AssetSelection.groups("guidance", "agent"),
    description=(
        "OIG guidance documents (catalog discovery, lake archive, passages, vectors) and the "
        "allow-listed AGENT views for Ask the data."
    ),
)

monthly_job = dg.define_asset_job(
    "monthly_job",
    selection=dg.AssetSelection.all(),
    config=ALL_YEARS,
    description=(
        "The monthly refresh: ingest (LEIE + any new CMS year), dbt, NPI matching, scoring, "
        "monitoring, guidance documents, export. Idempotent: files already loaded are skipped, and scoring is "
        "skipped when neither the model nor the features changed."
    ),
)

monthly_refresh = dg.ScheduleDefinition(
    name="monthly_refresh",
    job=monthly_job,
    cron_schedule=MONTHLY_CRON,
    execution_timezone="UTC",
    default_status=dg.DefaultScheduleStatus.STOPPED,
    description="12th of each month, 09:00 UTC. In AWS the EventBridge rule is the trigger.",
)

defs = dg.Definitions(
    assets=[
        cms_by_provider_files,
        cms_by_provider_raw_table,
        leie_files,
        leie_raw_tables,
        mpr_dbt_assets,
        npi_matching,
        guidance_docs,
        provider_scoring,
        source_freshness,
        live_check,
        serving_export,
        postgres_serving,
    ],
    jobs=[
        ingest_job,
        clean_job,
        features_job,
        scoring_job,
        monitoring_job,
        export_job,
        guidance_job,
        monthly_job,
    ],
    schedules=[monthly_refresh],
    resources={
        "storage": StorageResource.from_settings(settings),
        "snowflake": snowflake_resource(settings),
        "snowflake_export": snowflake_export_resource(settings),
        "dbt": DbtCliResource(project_dir=dbt_project),
    },
)
