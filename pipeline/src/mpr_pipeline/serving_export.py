"""Export the serving tables from Snowflake to the lake as Parquet (the S3 copy the app is rebuilt from).

Snowflake can't unload to this account's S3 (see snowflake_load.py), so the pipeline streams each
query result through Arrow batches into one Parquet file per table:

    serving/<export_id>/<table>.parquet
    serving/<export_id>/_manifest.json    tables, rows, columns, bytes
    serving/latest.json                   pointer to the newest complete export

The Parquet schema comes from Snowflake's column metadata, not from the first batch: the
connector picks the narrowest integer type per batch (int8 in one, int16 in the next), which a
single Parquet file can't hold. Integers become int64, decimals float64, VARIANT JSON text,
timestamps microseconds in UTC. Batches are grouped into row groups of ~250k rows (memory: one row group).
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from mpr_common.storage import Storage

SERVING_PREFIX = "serving"
LATEST_KEY = f"{SERVING_PREFIX}/latest.json"
ROW_GROUP_ROWS = 250_000

# snowflake.connector.constants FIELD_TYPES ids
_FIXED, _REAL, _TEXT, _DATE, _TIMESTAMP, _VARIANT = 0, 1, 2, 3, 4, 5
_TS_LTZ, _TS_TZ, _TS_NTZ, _OBJECT, _ARRAY, _BINARY, _TIME, _BOOLEAN = 6, 7, 8, 9, 10, 11, 12, 13


def arrow_type(type_code: int, scale: int | None) -> pa.DataType:
    if type_code == _FIXED:
        return pa.int64() if not scale else pa.float64()
    if type_code == _REAL:
        return pa.float64()
    if type_code == _DATE:
        return pa.date32()
    if type_code in (_TIMESTAMP, _TS_LTZ, _TS_TZ):
        return pa.timestamp("us", tz="UTC")
    if type_code == _TS_NTZ:
        return pa.timestamp("us")
    if type_code == _BOOLEAN:
        return pa.bool_()
    if type_code == _BINARY:
        return pa.binary()
    return pa.string()  # TEXT, VARIANT/OBJECT/ARRAY (JSON text), TIME


def schema_from_description(description: Sequence[Any]) -> pa.Schema:
    return pa.schema([pa.field(d[0].lower(), arrow_type(int(d[1]), d[5])) for d in description])


def conform(table: pa.Table, schema: pa.Schema) -> pa.Table:
    """Rename to the schema's names and cast; truncating nanoseconds is allowed."""
    table = table.rename_columns(schema.names)
    return table.cast(schema, safe=False)


@dataclass
class ExportedTable:
    name: str
    key: str
    uri: str
    rows: int
    bytes: int
    columns: list[str]


@dataclass
class ExportManifest:
    export_id: str
    created_at: str
    run_key: str
    tables: dict[str, ExportedTable] = field(default_factory=dict)

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2)

    @classmethod
    def from_json(cls, text: str) -> ExportManifest:
        doc = json.loads(text)
        tables = {k: ExportedTable(**v) for k, v in doc.pop("tables", {}).items()}
        return cls(**doc, tables=tables)


def new_export_id(run_key: str, now: datetime | None = None) -> str:
    now = now or datetime.now(UTC)
    return f"{now:%Y%m%dT%H%M%SZ}-{run_key[:8]}"


def export_query(cur: Any, sql: str, store: Storage, key: str) -> tuple[int, int, list[str]]:
    """Run `sql` and stream its result into one Parquet object. Returns rows, bytes, columns."""
    cur.execute(sql)
    schema = schema_from_description(cur.description)
    rows = 0
    with store.open_write(key, "application/vnd.apache.parquet") as sink:
        with pq.ParquetWriter(sink, schema, compression="zstd") as writer:
            # The connector's batches are small (hundreds to ~100k rows). Collect them into row
            # groups of about ROW_GROUP_ROWS: fewer, larger row groups compress better and read
            # faster, at the cost of holding one row group in memory.
            pending: list[pa.Table] = []
            pending_rows = 0
            for batch in cur.fetch_arrow_batches():
                part = conform(batch, schema)
                pending.append(part)
                pending_rows += part.num_rows
                if pending_rows >= ROW_GROUP_ROWS:
                    writer.write_table(pa.concat_tables(pending))
                    rows += pending_rows
                    pending, pending_rows = [], 0
            if pending or rows == 0:
                writer.write_table(pa.concat_tables(pending) if pending else schema.empty_table())
                rows += pending_rows
        size = sink.tell()
    return rows, size, schema.names


def read_manifest(store: Storage, export_id: str | None = None) -> ExportManifest:
    if export_id is None:
        export_id = json.loads(store.read_bytes(LATEST_KEY))["export_id"]
    return ExportManifest.from_json(
        store.read_bytes(f"{SERVING_PREFIX}/{export_id}/_manifest.json").decode()
    )


def write_manifest(store: Storage, manifest: ExportManifest) -> None:
    store.write_bytes(
        f"{SERVING_PREFIX}/{manifest.export_id}/_manifest.json",
        manifest.to_json().encode(),
        "application/json",
    )
    pointer = {
        "export_id": manifest.export_id,
        "created_at": manifest.created_at,
        "manifest": store.uri(f"{SERVING_PREFIX}/{manifest.export_id}/_manifest.json"),
    }
    store.write_bytes(LATEST_KEY, json.dumps(pointer, indent=2).encode(), "application/json")
