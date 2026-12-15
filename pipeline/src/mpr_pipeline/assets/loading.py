"""Shared step: load every stored-but-not-loaded file of a source into its RAW table, verifying row counts.

Per file: read the Parquet from the lake -> PUT into the Snowflake internal landing stage (from
memory, nothing on local disk) -> COPY INTO the RAW table -> REMOVE the staged copy. See
snowflake_load.py for why an internal stage is used.
"""

from __future__ import annotations

import io
import time
from collections.abc import Callable, Mapping
from typing import Any

import dagster as dg
from dagster_snowflake import SnowflakeResource

from mpr_common.storage import Storage
from mpr_pipeline.manifest import ManifestEntry, ManifestStore, Status, now_utc
from mpr_pipeline.snowflake_load import (
    RAW_PREFIX,
    build_copy_sql,
    build_put_sql,
    build_remove_sql,
    ensure_landing_stage,
    ensure_raw_table,
    rows_loaded,
    sql_literal,
)


def load_pending(
    context: dg.AssetExecutionContext,
    snowflake: SnowflakeResource,
    manifest: ManifestStore,
    store: Storage,
    *,
    source: str,
    table: str,
    extra_columns: Mapping[str, str],
    constants_for: Callable[[ManifestEntry], Mapping[str, object]],
) -> list[dict[str, Any]]:
    pending = manifest.pending_loads(source)
    if not pending:
        context.log.info(f"{source}: nothing new to load")
        return []
    results: list[dict[str, Any]] = []
    with snowflake.get_connection() as conn:
        cur = conn.cursor()
        tag = f"mpr:{context.run_id}:{context.asset_key.to_user_string()}"
        cur.execute(f"ALTER SESSION SET QUERY_TAG = {sql_literal(tag)}")
        ensure_landing_stage(cur)
        for entry in pending:
            key = entry.details["storage_key"]
            columns = entry.details["columns"]
            added = ensure_raw_table(cur, table, columns, extra_columns)
            if added:
                context.log.info(f"{table}: added columns {added}")
            started = time.monotonic()
            data = store.read_bytes(key)
            cur.execute(build_put_sql(key), file_stream=io.BytesIO(data))
            put_seconds = round(time.monotonic() - started, 1)
            cur.execute(
                build_copy_sql(
                    table,
                    key,
                    columns,
                    constants_for(entry),
                    source_url=entry.source_url,
                    run_id=context.run_id,
                )
            )
            loaded = rows_loaded(cur)
            if loaded == 0:
                # Already loaded by an earlier run whose manifest update didn't finish: count it instead.
                cur.execute(
                    f"SELECT COUNT(*) FROM {table} WHERE _FILE = %s", (key[len(RAW_PREFIX) :],)
                )
                row = cur.fetchone()
                loaded = int(row[0]) if row else 0
            cur.execute(build_remove_sql(key))
            seconds = round(time.monotonic() - started, 1)
            if entry.rows_source is not None and loaded != entry.rows_source:
                raise dg.Failure(
                    description=(
                        f"{source} {entry.item}: loaded {loaded} rows into {table} "
                        f"but the file has {entry.rows_source}"
                    )
                )
            entry.rows_loaded = loaded
            entry.status = Status.LOADED
            entry.loaded_at = now_utc()
            entry.target_table = table
            entry.details["load_seconds"] = seconds
            entry.details["put_seconds"] = put_seconds
            manifest.upsert(entry)
            context.log.info(
                f"{source} {entry.item} ({entry.release}): {loaded:,} rows in {seconds}s "
                f"(upload {put_seconds}s, {len(data) / 1e6:.0f} MB)"
            )
            results.append(
                {
                    "item": entry.item,
                    "release": entry.release,
                    "rows": loaded,
                    "mb": round(len(data) / 1e6, 1),
                    "seconds": seconds,
                }
            )
    return results


def markdown_table(rows: list[dict[str, Any]]) -> str:
    if not rows:
        return "_nothing to do_"
    headers = list(rows[0])
    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    lines += ["| " + " | ".join(str(r.get(h, "")) for h in headers) + " |" for r in rows]
    return "\n".join(lines)
