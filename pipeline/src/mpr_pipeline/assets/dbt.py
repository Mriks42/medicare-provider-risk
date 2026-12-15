"""dbt models, seeds and tests as Dagster assets (dagster-dbt).

The dbt project lives in <repo>/dbt (override with DBT_PROJECT_DIR, e.g. in the container).
Dagster reads dbt/target/manifest.json: `make dbt-parse` writes it, and `dagster dev` refreshes it.
dbt sources point at the ingest assets and at npi_matching through `meta.dagster.asset_key` in
models/sources.yml, so one job runs dbt -> npi_matching -> dbt in the right order.
"""

import os
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

import dagster as dg
from dagster_dbt import DagsterDbtTranslator, DbtCliResource, DbtProject, dbt_assets

DBT_PROJECT_DIR = Path(
    os.environ.get("DBT_PROJECT_DIR", Path(__file__).resolve().parents[4] / "dbt")
)

dbt_project = DbtProject(
    project_dir=DBT_PROJECT_DIR, profiles_dir=DBT_PROJECT_DIR, target="snowflake"
)
dbt_project.prepare_if_dev()


class MprDbtTranslator(DagsterDbtTranslator):
    def get_group_name(self, dbt_resource_props: Mapping[str, Any]) -> str | None:
        if dbt_resource_props.get("resource_type") == "seed":
            return "reference"
        fqn = dbt_resource_props.get("fqn") or []
        return fqn[1] if len(fqn) > 2 else "clean"


@dbt_assets(manifest=dbt_project.manifest_path, dagster_dbt_translator=MprDbtTranslator())
def mpr_dbt_assets(context: dg.AssetExecutionContext, dbt: DbtCliResource) -> Iterator[Any]:
    yield from dbt.cli(["build"], context=context).stream()
