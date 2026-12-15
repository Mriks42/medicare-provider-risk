"""Export assets: serving tables -> lake Parquet -> Postgres.

serving_export     reads MPR.SERVING.* as the read-only APP_EXPORT role and writes
                   serving/<export_id>/<table>.parquet + manifest + serving/latest.json.
postgres_serving   loads that export into Postgres (local Docker now, RDS in M8). Without
                   POSTGRES_HOST it does nothing, which is the case in AWS until M8.
                   `python -m mpr_pipeline.postgres_load` does the same without Dagster or
                   Snowflake, e.g. to rebuild Postgres after the Snowflake trial.
"""

import time
from datetime import UTC, datetime
from typing import Any

import dagster as dg
from dagster_snowflake import SnowflakeResource

from mpr_common.serving import SERVING_TABLES
from mpr_common.settings import get_settings
from mpr_pipeline.assets.loading import markdown_table
from mpr_pipeline.postgres_load import load_export
from mpr_pipeline.resources import StorageResource
from mpr_pipeline.serving_export import (
    SERVING_PREFIX,
    ExportedTable,
    ExportManifest,
    export_query,
    new_export_id,
    read_manifest,
    write_manifest,
)
from mpr_pipeline.snowflake_load import sql_literal

SERVING_SCHEMA = "MPR.SERVING"


def export_tables(cur: Any, store: Any, run_key: str, names: list[str], log: Any) -> ExportManifest:
    manifest = ExportManifest(
        export_id=new_export_id(run_key),
        created_at=datetime.now(UTC).isoformat(timespec="seconds"),
        run_key=run_key,
    )
    for name in names:
        started = time.monotonic()
        key = f"{SERVING_PREFIX}/{manifest.export_id}/{name}.parquet"
        rows, size, columns = export_query(
            cur, f"select * from {SERVING_SCHEMA}.{name.upper()}", store, key
        )
        manifest.tables[name] = ExportedTable(name, key, store.uri(key), rows, size, columns)
        log.info(
            f"exported {name}: {rows:,} rows, {size / 1e6:.1f} MB in "
            f"{time.monotonic() - started:.0f}s -> {store.uri(key)}"
        )
    write_manifest(store, manifest)
    return manifest


@dg.asset(
    group_name="export",
    kinds={"snowflake", "s3"},
    deps=[dg.AssetKey(["SERVING", name]) for name in SERVING_TABLES],
    description=(
        "Serving tables exported from Snowflake (as APP_EXPORT, read-only) to "
        "serving/<export_id>/<table>.parquet in the lake, plus serving/latest.json."
    ),
)
def serving_export(
    context: dg.AssetExecutionContext,
    storage: StorageResource,
    snowflake_export: SnowflakeResource,
) -> dg.MaterializeResult:
    store = storage.get()
    with snowflake_export.get_connection() as conn:
        cur = conn.cursor()
        cur.execute(
            f"ALTER SESSION SET QUERY_TAG = {sql_literal(f'mpr:{context.run_id}:serving_export')}"
        )
        manifest = export_tables(cur, store, context.run_id, list(SERVING_TABLES), context.log)
    table = [
        {"table": t.name, "rows": t.rows, "mb": round(t.bytes / 1e6, 1)}
        for t in manifest.tables.values()
    ]
    return dg.MaterializeResult(
        metadata={
            "export_id": manifest.export_id,
            "manifest": store.uri(f"{SERVING_PREFIX}/{manifest.export_id}/_manifest.json"),
            "tables": dg.MetadataValue.md(markdown_table(table)),
        }
    )


@dg.asset(
    group_name="export",
    kinds={"postgres"},
    deps=[serving_export],
    description="The latest serving export loaded into Postgres (schema serving), table by table.",
)
def postgres_serving(
    context: dg.AssetExecutionContext, storage: StorageResource
) -> dg.MaterializeResult:
    settings = get_settings()
    if not settings.postgres_host:
        context.log.info("POSTGRES_HOST is not set: the export stops at the lake (S3).")
        return dg.MaterializeResult(metadata={"skipped": "no Postgres configured"})
    store = storage.get()
    manifest = read_manifest(store)
    results = load_export(settings, store, manifest)
    return dg.MaterializeResult(
        metadata={
            "export_id": manifest.export_id,
            "postgres": f"{settings.postgres_host}:{settings.postgres_port}/{settings.postgres_db}",
            "tables": dg.MetadataValue.md(markdown_table(results)),
        }
    )
