"""Load a serving export from the lake into Postgres (schema `serving`). Needs no Snowflake.

    uv run python -m mpr_pipeline.postgres_load                 # the latest export
    uv run python -m mpr_pipeline.postgres_load --export-id X   # a specific one

Per table, in ONE transaction: create <table>__new from the Parquet schema, COPY the rows in,
add the primary key and indexes from mpr_common.serving, then drop the old table and rename the
new one. Readers see the old table until the commit, and a failed load leaves it untouched. Each
load is recorded in serving.export_log.
"""

from __future__ import annotations

import argparse
import io
import logging
import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

import pyarrow as pa
import pyarrow.csv as pacsv
import pyarrow.parquet as pq

from mpr_common.serving import POSTGRES_SCHEMA, SERVING_TABLES, TableSpec
from mpr_common.settings import Settings, get_settings
from mpr_common.storage import Storage, build_storage
from mpr_pipeline.serving_export import ExportManifest, read_manifest

log = logging.getLogger(__name__)
BATCH_ROWS = 100_000


def q(name: str) -> str:
    """Quoted identifier."""
    return '"' + name.replace('"', '""') + '"'


def export_log_ddl(schema: str) -> str:
    return f"""
create table if not exists {q(schema)}.export_log (
    export_id   text not null,
    table_name  text not null,
    rows        bigint not null,
    source_uri  text not null,
    seconds     double precision,
    loaded_at   timestamptz not null default now()
)
"""


def pg_type(
    field: pa.Field, json_columns: Sequence[str] = (), vector_columns: dict[str, int] | None = None
) -> str:
    t = field.type
    if field.name in json_columns:
        return "jsonb"
    if vector_columns and field.name in vector_columns:
        return f"vector({vector_columns[field.name]})"
    if pa.types.is_boolean(t):
        return "boolean"
    if pa.types.is_int8(t) or pa.types.is_int16(t):
        return "smallint"
    if pa.types.is_int32(t):
        return "integer"
    if pa.types.is_integer(t):
        return "bigint"
    if pa.types.is_float32(t):
        return "real"
    if pa.types.is_floating(t):
        return "double precision"
    if pa.types.is_decimal(t):
        return "numeric"
    if pa.types.is_date(t):
        return "date"
    if pa.types.is_timestamp(t):
        return "timestamptz" if t.tz else "timestamp"
    if pa.types.is_binary(t) or pa.types.is_large_binary(t):
        return "bytea"
    return "text"


def create_table_sql(
    table: str, schema: pa.Schema, spec: TableSpec | None, pg_schema: str = POSTGRES_SCHEMA
) -> str:
    json_cols = spec.json_columns if spec else ()
    vec_cols = dict(spec.vector_columns) if spec else {}
    cols = ",\n    ".join(f"{q(f.name)} {pg_type(f, json_cols, vec_cols)}" for f in schema)
    return f"create table {q(pg_schema)}.{q(table)} (\n    {cols}\n)"


@dataclass
class IndexPlan:
    """Statements to index the __new table, and to rename its objects after the swap."""

    build: list[str]
    rename: list[str]


def index_plan(
    table: str,
    spec: TableSpec | None,
    pg_schema: str = POSTGRES_SCHEMA,
    columns: Sequence[str] | None = None,
) -> IndexPlan:
    s = q(pg_schema)
    new = f"{table}__new"
    build: list[str] = []
    rename: list[str] = []
    if spec and spec.primary_key:
        cols = ", ".join(q(c) for c in spec.primary_key)
        build.append(
            f"alter table {s}.{q(new)} add constraint {q(new + '_pkey')} primary key ({cols})"
        )
        rename.append(
            f"alter table {s}.{q(table)} rename constraint {q(new + '_pkey')} "
            f"to {q(table + '_pkey')}"
        )
    for i, index in enumerate(spec.indexes if spec else ()):
        cols = ", ".join(q(c) for c in index)
        build.append(f"create index {q(f'{new}_ix{i}')} on {s}.{q(new)} ({cols})")
        rename.append(f"alter index {s}.{q(f'{new}_ix{i}')} rename to {q(f'{table}_ix{i}')}")
    present = set(columns) if columns is not None else None  # the export's columns, if known
    for column in spec.trgm_columns if spec else ():
        if present is not None and column not in present:
            continue
        name = f"{new}_{column}_trgm"
        build.append(f"create index {q(name)} on {s}.{q(new)} using gin ({q(column)} gin_trgm_ops)")
        rename.append(f"alter index {s}.{q(name)} rename to {q(f'{table}_{column}_trgm')}")
    for column, _dims in spec.vector_columns if spec else ():
        if present is not None and column not in present:
            continue
        name = f"{new}_{column}_hnsw"
        build.append(
            f"create index {q(name)} on {s}.{q(new)} using hnsw ({q(column)} vector_cosine_ops)"
        )
        rename.append(f"alter index {s}.{q(name)} rename to {q(f'{table}_{column}_hnsw')}")
    return IndexPlan(build, rename)


def csv_chunks(batches: Iterable[pa.RecordBatch]) -> Iterable[bytes]:
    options = pacsv.WriteOptions(include_header=False)
    for batch in batches:
        buf = io.BytesIO()
        pacsv.write_csv(pa.Table.from_batches([batch]), buf, write_options=options)
        yield buf.getvalue()


def load_table(
    conn: Any,
    store: Storage,
    export_id: str,
    name: str,
    key: str,
    *,
    pg_schema: str = POSTGRES_SCHEMA,
) -> tuple[int, float]:
    """Swap one serving table in from a Parquet object. Returns rows and seconds."""
    from psycopg import sql

    started = time.monotonic()
    spec = SERVING_TABLES.get(name)
    parquet = pq.ParquetFile(io.BytesIO(store.read_bytes(key)))
    schema = parquet.schema_arrow
    s = q(pg_schema)
    new = f"{name}__new"
    plan = index_plan(name, spec, pg_schema, schema.names)
    columns = ", ".join(q(f.name) for f in schema)
    with conn.transaction(), conn.cursor() as cur:
        cur.execute(f"drop table if exists {s}.{q(new)}")
        cur.execute(create_table_sql(new, schema, spec, pg_schema))
        with cur.copy(f"copy {s}.{q(new)} ({columns}) from stdin with (format csv)") as copy:
            for chunk in csv_chunks(parquet.iter_batches(batch_size=BATCH_ROWS)):
                copy.write(chunk)
        cur.execute(f"select count(*) from {s}.{q(new)}")
        rows = int(cur.fetchone()[0])
        if rows != parquet.metadata.num_rows:
            raise RuntimeError(
                f"{name}: loaded {rows} rows, the file has {parquet.metadata.num_rows}"
            )
        for stmt in plan.build:
            cur.execute(stmt)
        if spec:  # utility statements can't take bind parameters: quote client-side
            cur.execute(
                sql.SQL("comment on table {}.{} is {}").format(
                    sql.Identifier(pg_schema),
                    sql.Identifier(new),
                    sql.Literal(f"{spec.description} Export {export_id}."),
                )
            )
        cur.execute(f"drop table if exists {s}.{q(name)} cascade")
        cur.execute(f"alter table {s}.{q(new)} rename to {q(name)}")
        for stmt in plan.rename:
            cur.execute(stmt)
        cur.execute(
            f"insert into {s}.export_log (export_id, table_name, rows, source_uri, seconds) "
            "values (%s, %s, %s, %s, %s)",
            (export_id, name, rows, store.uri(key), round(time.monotonic() - started, 2)),
        )
    with conn.cursor() as cur:  # outside the swap transaction (vacuum can't run inside one)
        # vacuum sets the visibility map, so counts use index-only scans instead of reading the
        # whole table (on a small RDS instance the 1.1 GB provider_risk doesn't fit in memory);
        # analyze gives the planner statistics
        cur.execute(f"vacuum (analyze) {s}.{q(name)}")
    return rows, round(time.monotonic() - started, 2)


def connect(settings: Settings) -> Any:
    import psycopg

    return psycopg.connect(
        host=settings.postgres_host,
        port=settings.postgres_port,
        dbname=settings.postgres_db,
        user=settings.postgres_user,
        password=settings.postgres_password,
        sslmode=settings.postgres_sslmode,
        connect_timeout=10,
        autocommit=True,
        application_name="mpr-pipeline-export",
    )


def prepare_schema(conn: Any, pg_schema: str = POSTGRES_SCHEMA) -> None:
    with conn.cursor() as cur:
        # only when missing: `create schema if not exists` needs CREATE on the database even when
        # the schema is there, and on RDS mpr_loader owns `serving` but may not create schemas
        cur.execute("select 1 from pg_namespace where nspname = %s", (pg_schema,))
        if cur.fetchone() is None:
            cur.execute(f"create schema {q(pg_schema)}")
        cur.execute(export_log_ddl(pg_schema))
        if any(spec.vector_columns for spec in SERVING_TABLES.values()):
            # pgvector: in the Docker image locally; on RDS created by `mpr_api.cli bootstrap-db`
            cur.execute("create extension if not exists vector")
        if any(spec.trgm_columns for spec in SERVING_TABLES.values()):
            cur.execute("create extension if not exists pg_trgm")


def load_export(
    settings: Settings,
    store: Storage,
    manifest: ExportManifest,
    tables: Sequence[str] = (),
    *,
    conn: Any = None,
    pg_schema: str = POSTGRES_SCHEMA,
) -> list[dict[str, Any]]:
    """Load every table of an export (or only `tables`). Opens a connection unless given one."""
    own = conn is None
    conn = conn or connect(settings)
    results: list[dict[str, Any]] = []
    try:
        prepare_schema(conn, pg_schema)
        for name, exported in manifest.tables.items():
            if tables and name not in tables:
                continue
            rows, seconds = load_table(
                conn, store, manifest.export_id, name, exported.key, pg_schema=pg_schema
            )
            log.info("postgres %s.%s: %s rows in %ss", pg_schema, name, f"{rows:,}", seconds)
            results.append({"table": name, "rows": rows, "seconds": seconds})
    finally:
        if own:
            conn.close()
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--export-id", help="default: serving/latest.json")
    parser.add_argument("--table", action="append", default=[], help="load only these tables")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = get_settings()
    if not settings.postgres_host:
        raise SystemExit("POSTGRES_HOST is not set")
    store = build_storage(settings)
    manifest = read_manifest(store, args.export_id)
    print(
        f"loading export {manifest.export_id} into {settings.postgres_host}/{settings.postgres_db}"
    )
    for r in load_export(settings, store, manifest, args.table):
        print(f"  {r['table']}: {r['rows']:,} rows in {r['seconds']}s")


if __name__ == "__main__":
    main()
