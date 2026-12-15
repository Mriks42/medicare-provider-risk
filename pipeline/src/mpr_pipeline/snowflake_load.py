"""Load Parquet files from the lake raw zone into Snowflake RAW tables with COPY INTO.

The AWS account is an AWS "projects" account whose managed resource control policy blocks
principals outside the AWS organization, Snowflake's storage-integration user included. So Snowflake
cannot read the S3 bucket through an external stage. Instead the pipeline PUTs each Parquet file
from the lake into a Snowflake internal stage (LANDING_STAGE), COPYs it, then REMOVEs the staged copy.
S3 stays the permanent archive. EXTERNAL_RAW_STAGE is kept for an upgraded account.

Raw tables keep every source column as VARCHAR, plus lineage columns (release, source URL, file,
load time, run id). New source columns are added automatically, so older and newer CMS layouts
(56 vs 81 columns) land in the same table.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

LANDING_STAGE = "MPR.RAW.LANDING_STAGE"
EXTERNAL_RAW_STAGE = "MPR.RAW.S3_RAW_STAGE"
RAW_PREFIX = "raw/"
PARQUET_FORMAT = "MPR.RAW.PARQUET_FF"

LINEAGE_COLUMNS: dict[str, str] = {
    "_SOURCE_URL": "VARCHAR",
    "_FILE": "VARCHAR",
    "_LOADED_AT": "TIMESTAMP_TZ",
    "_RUN_ID": "VARCHAR",
}


def sf_ident(name: str) -> str:
    """Source column name -> unquoted Snowflake identifier (Rndrng_NPI -> RNDRNG_NPI)."""
    ident = re.sub(r"[^0-9A-Za-z_]", "_", name.strip()).upper()
    return f"_{ident}" if ident[:1].isdigit() else ident


def sql_literal(value: object) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, int | float):
        return str(value)
    text = str(value).replace("\\", "\\\\").replace("'", "''")
    return f"'{text}'"


def stage_location(storage_key: str, stage: str = LANDING_STAGE) -> tuple[str, str]:
    """raw/leie/release=X/UPDATED.parquet -> ('@MPR.RAW.LANDING_STAGE/leie/release=X/', 'UPDATED.parquet')."""
    if not storage_key.startswith(RAW_PREFIX):
        raise ValueError(f"not in the raw zone: {storage_key}")
    rel = storage_key[len(RAW_PREFIX) :]
    folder, _, filename = rel.rpartition("/")
    return f"@{stage}/{folder}/", filename


def ensure_landing_stage(cur: Any) -> None:
    cur.execute(
        f"CREATE FILE FORMAT IF NOT EXISTS {PARQUET_FORMAT} TYPE = PARQUET "
        "COMMENT = 'Parquet files written by the ingest assets'"
    )
    cur.execute(
        f"CREATE STAGE IF NOT EXISTS {LANDING_STAGE} FILE_FORMAT = {PARQUET_FORMAT} "
        "COMMENT = 'Transient landing area: files are PUT from the S3 lake, loaded, then removed'"
    )


def build_put_sql(storage_key: str, stage: str = LANDING_STAGE) -> str:
    """PUT statement for an in-memory upload (pass the bytes with cursor.execute(..., file_stream=...))."""
    location, filename = stage_location(storage_key, stage)
    return f"PUT 'file://{filename}' '{location}' AUTO_COMPRESS = FALSE OVERWRITE = TRUE"


def build_remove_sql(storage_key: str, stage: str = LANDING_STAGE) -> str:
    location, filename = stage_location(storage_key, stage)
    return f"REMOVE '{location}{filename}'"


def ensure_raw_table(
    cur: Any, table: str, source_columns: Sequence[str], extra_columns: Mapping[str, str]
) -> list[str]:
    """Create the table if needed and add any missing columns. Returns the columns added."""
    defs = [f"{sf_ident(c)} VARCHAR" for c in source_columns]
    defs += [f"{name} {typ}" for name, typ in {**extra_columns, **LINEAGE_COLUMNS}.items()]
    cur.execute(f"CREATE TABLE IF NOT EXISTS {table} ({', '.join(defs)})")
    cur.execute(f"SHOW COLUMNS IN TABLE {table}")
    existing = {row[2].upper() for row in cur.fetchall()}
    added = []
    for column in source_columns:
        ident = sf_ident(column)
        if ident not in existing:
            cur.execute(f"ALTER TABLE {table} ADD COLUMN {ident} VARCHAR")
            added.append(ident)
    return added


def build_copy_sql(
    table: str,
    storage_key: str,
    source_columns: Sequence[str],
    constants: Mapping[str, object],
    *,
    source_url: str,
    run_id: str,
    stage: str = LANDING_STAGE,
) -> str:
    location, filename = stage_location(storage_key, stage)
    target = [sf_ident(c) for c in source_columns] + list(constants) + list(LINEAGE_COLUMNS)
    select = ['$1:"{}"::VARCHAR'.format(c.replace('"', '""')) for c in source_columns]
    select += [sql_literal(v) for v in constants.values()]
    select += [
        sql_literal(source_url),
        "METADATA$FILENAME",
        "CURRENT_TIMESTAMP()",
        sql_literal(run_id),
    ]
    return (
        f"COPY INTO {table} ({', '.join(target)}) "
        f"FROM (SELECT {', '.join(select)} FROM {location}) "
        f"FILES = ({sql_literal(filename)}) "
        f"FILE_FORMAT = (FORMAT_NAME = '{PARQUET_FORMAT}') "
        "ON_ERROR = ABORT_STATEMENT"
    )


def rows_loaded(cur: Any) -> int:
    """Sum rows_loaded from a COPY INTO result (0 if no file was processed)."""
    names = [d[0].lower() for d in cur.description]
    if "rows_loaded" not in names:
        return 0
    idx = names.index("rows_loaded")
    return sum(int(r[idx] or 0) for r in cur.fetchall())
