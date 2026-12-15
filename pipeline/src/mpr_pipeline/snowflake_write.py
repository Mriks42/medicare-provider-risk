"""Write small Python-produced tables (API cache, match results) to Snowflake.

Rows go into one in-memory Parquet file, are PUT into the internal landing stage, then COPYed
and removed, the same path the RAW loader uses (see snowflake_load.py for why there is no S3
external stage). Every Parquet column is a string; the COPY casts it to the declared type.
`replace_table` builds a new table and swaps it in, so readers never see a half-written one.
"""

from __future__ import annotations

import io
import uuid
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from mpr_pipeline.snowflake_load import (
    LANDING_STAGE,
    PARQUET_FORMAT,
    ensure_landing_stage,
    rows_loaded,
    sql_literal,
)


def _text(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def parquet_bytes(columns: Sequence[str], rows: Sequence[Mapping[str, Any]]) -> bytes:
    table = pa.table(
        {c: pa.array([_text(r.get(c)) for r in rows], type=pa.string()) for c in columns}
    )
    buf = io.BytesIO()
    pq.write_table(table, buf)
    return buf.getvalue()


def create_table_sql(table: str, columns: Mapping[str, str], *, replace: bool = False) -> str:
    defs = ", ".join(f"{name.upper()} {typ}" for name, typ in columns.items())
    verb = "CREATE OR REPLACE TABLE" if replace else "CREATE TABLE IF NOT EXISTS"
    return f"{verb} {table} ({defs})"


def copy_sql(table: str, columns: Mapping[str, str], folder: str, filename: str) -> str:
    target = ", ".join(c.upper() for c in columns)
    select = ", ".join(_select_expr(c, typ) for c, typ in columns.items())
    return (
        f"COPY INTO {table} ({target}) FROM (SELECT {select} FROM {folder}) "
        f"FILES = ({sql_literal(filename)}) FILE_FORMAT = (FORMAT_NAME = '{PARQUET_FORMAT}') "
        "ON_ERROR = ABORT_STATEMENT"
    )


def write_rows(
    cur: Any,
    table: str,
    columns: Mapping[str, str],
    rows: Sequence[Mapping[str, Any]],
    *,
    replace: bool = False,
) -> int:
    """Append rows (or replace the table's contents when replace=True). Returns rows loaded."""
    cur.execute(create_table_sql(table, columns, replace=replace))
    if not rows:
        return 0
    ensure_landing_stage(cur)
    folder = f"@{LANDING_STAGE}/_writes/{table.rsplit('.', 1)[-1].lower()}/"
    filename = f"{uuid.uuid4().hex}.parquet"
    data = parquet_bytes(list(columns), rows)
    cur.execute(
        f"PUT 'file://{filename}' '{folder}' AUTO_COMPRESS = FALSE OVERWRITE = TRUE",
        file_stream=io.BytesIO(data),
    )
    try:
        cur.execute(copy_sql(table, columns, folder, filename))
        loaded = rows_loaded(cur)
    finally:
        cur.execute(f"REMOVE '{folder}{filename}'")
    if loaded != len(rows):
        raise RuntimeError(f"{table}: loaded {loaded} rows, expected {len(rows)}")
    return loaded


def _select_expr(column: str, typ: str) -> str:
    if typ.upper() in ("VARIANT", "OBJECT", "ARRAY"):
        return f'PARSE_JSON($1:"{column}"::VARCHAR)'
    return f'$1:"{column}"::{typ}'


def write_arrow(
    cur: Any,
    table: str,
    columns: Mapping[str, str],
    data: pa.Table,
    *,
    chunk_rows: int = 500_000,
) -> int:
    """Append a typed Arrow table (large outputs such as scores). Returns rows loaded.

    The table is split into Parquet files of `chunk_rows`, PUT from memory into one folder of the
    landing stage, loaded with a single COPY, then removed. VARIANT columns hold JSON text and are
    parsed during the COPY. Pass timestamps as ISO strings with an offset, so the session time
    zone can't shift them.
    """
    cur.execute(create_table_sql(table, columns))
    if data.num_rows == 0:
        return 0
    ensure_landing_stage(cur)
    folder = f"@{LANDING_STAGE}/_writes/{table.rsplit('.', 1)[-1].lower()}/{uuid.uuid4().hex}/"
    names: list[str] = []
    try:
        for i, start in enumerate(range(0, data.num_rows, chunk_rows)):
            buf = io.BytesIO()
            pq.write_table(data.slice(start, chunk_rows), buf, compression="zstd")
            name = f"part-{i:05d}.parquet"
            cur.execute(
                f"PUT 'file://{name}' '{folder}' AUTO_COMPRESS = FALSE OVERWRITE = TRUE",
                file_stream=io.BytesIO(buf.getvalue()),
            )
            names.append(name)
        target = ", ".join(c.upper() for c in columns)
        select = ", ".join(_select_expr(c, typ) for c, typ in columns.items())
        files = ", ".join(sql_literal(n) for n in names)
        cur.execute(
            f"COPY INTO {table} ({target}) FROM (SELECT {select} FROM {folder}) "
            f"FILES = ({files}) FILE_FORMAT = (FORMAT_NAME = '{PARQUET_FORMAT}') "
            "ON_ERROR = ABORT_STATEMENT"
        )
        loaded = rows_loaded(cur)
    finally:
        cur.execute(f"REMOVE '{folder}'")
    if loaded != data.num_rows:
        raise RuntimeError(f"{table}: loaded {loaded} rows, expected {data.num_rows}")
    return loaded


def replace_table(
    cur: Any, table: str, columns: Mapping[str, str], rows: Sequence[Mapping[str, Any]]
) -> int:
    staging = f"{table}__NEW"
    loaded = write_rows(cur, staging, columns, rows, replace=True)
    cur.execute(f"CREATE TABLE IF NOT EXISTS {table} LIKE {staging}")
    cur.execute(f"ALTER TABLE {table} SWAP WITH {staging}")
    cur.execute(f"DROP TABLE IF EXISTS {staging}")
    return loaded
