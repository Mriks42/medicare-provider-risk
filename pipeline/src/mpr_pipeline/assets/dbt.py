"""dbt models, seeds and tests as Dagster assets (dagster-dbt).

The dbt project lives in <repo>/dbt (override with DBT_PROJECT_DIR, e.g. in the container).
Dagster reads dbt/target/manifest.json: `make dbt-parse` writes it, and `dagster dev` refreshes it.
dbt sources point at the Python assets that write them through `meta.dagster.asset_key` in
models/sources.yml, so one job runs dbt -> npi_matching -> dbt -> scoring -> dbt (serving) in
the right order.

Every dbt invocation's results (models, seeds, tests: status, failures, time) are appended to
MPR.OPS.DBT_RESULTS for the data health page, including invocations that fail.
"""

import os
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

import dagster as dg
from dagster_dbt import DagsterDbtTranslator, DbtCliResource, DbtProject, dbt_assets
from dagster_snowflake import SnowflakeResource

from mpr_pipeline.monitoring import dbt_result_rows
from mpr_pipeline.ops_tables import DBT_RESULTS_COLUMNS, DBT_RESULTS_TABLE
from mpr_pipeline.ops_tables import ensure_all as ensure_ops_tables
from mpr_pipeline.snowflake_write import write_rows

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
def mpr_dbt_assets(
    context: dg.AssetExecutionContext, dbt: DbtCliResource, snowflake: SnowflakeResource
) -> Iterator[Any]:
    with snowflake.get_connection() as conn:  # the serving views need these to exist
        ensure_ops_tables(conn.cursor())
    invocation = dbt.cli(["build"], context=context, raise_on_error=False)
    yield from invocation.stream()
    try:
        rows = dbt_result_rows(context.run_id, invocation.get_artifact("run_results.json"))
        with snowflake.get_connection() as conn:
            write_rows(conn.cursor(), DBT_RESULTS_TABLE, DBT_RESULTS_COLUMNS, rows)
        failed = [r["name"] for r in rows if r["status"] in ("error", "fail")]
        context.log.info(f"dbt: {len(rows)} results recorded, {len(failed)} failed {failed[:10]}")
    except Exception as e:  # recording results must never hide the dbt outcome itself
        context.log.warning(f"could not record dbt results: {type(e).__name__}: {e}")
    if not invocation.is_successful():
        raise dg.Failure("dbt build failed; see the dbt output and MPR.OPS.DBT_RESULTS")
