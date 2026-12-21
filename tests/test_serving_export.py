"""Serving export: Snowflake metadata -> Arrow schema, Parquet in storage, Postgres swap-load."""

from __future__ import annotations

import io
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from mpr_common.serving import SERVING_TABLES
from mpr_common.settings import Settings
from mpr_common.storage import LocalStorage
from mpr_pipeline.postgres_load import (
    create_table_sql,
    csv_chunks,
    index_plan,
    load_export,
    pg_type,
)
from mpr_pipeline.serving_export import (
    ExportedTable,
    ExportManifest,
    conform,
    export_query,
    read_manifest,
    schema_from_description,
    write_manifest,
)

# (name, type_code, display_size, internal_size, precision, scale, is_nullable), as the connector
DESCRIPTION = [
    ("NPI", 2, None, None, None, None, True),
    ("RANK", 0, None, None, 38, 0, True),
    ("SCORE", 0, None, None, 38, 6, True),
    ("PERCENTILE", 1, None, None, None, None, True),
    ("REASONS", 5, None, None, None, None, True),
    ("SCORED_AT", 7, None, None, None, 9, True),
    ("CURRENTLY_EXCLUDED", 13, None, None, None, None, True),
    ("EXCLUDED_ON", 3, None, None, None, None, True),
]


def test_schema_from_snowflake_metadata() -> None:
    schema = schema_from_description(DESCRIPTION)
    assert schema.names == [
        "npi",
        "rank",
        "score",
        "percentile",
        "reasons",
        "scored_at",
        "currently_excluded",
        "excluded_on",
    ]
    assert schema.field("rank").type == pa.int64()
    assert schema.field("score").type == pa.float64()
    assert schema.field("reasons").type == pa.string()
    assert schema.field("scored_at").type == pa.timestamp("us", tz="UTC")
    assert schema.field("excluded_on").type == pa.date32()


def _batch(rank_type: pa.DataType, ranks: list[int]) -> pa.Table:
    """A batch the way the connector returns it: upper-case names, narrowest int type."""
    n = len(ranks)
    return pa.table(
        {
            "NPI": pa.array([f"10{i}" for i in range(n)]),
            "RANK": pa.array(ranks, type=rank_type),
            "SCORE": pa.array([0.5] * n),
            "PERCENTILE": pa.array([99.0] * n),
            "REASONS": pa.array(['[{"feature": "x"}]'] * n),
            "SCORED_AT": pa.array(
                [datetime(2026, 12, 15, 10, tzinfo=UTC)] * n, type=pa.timestamp("ns", tz="UTC")
            ),
            "CURRENTLY_EXCLUDED": pa.array([False] * n),
            "EXCLUDED_ON": pa.array([None] * n, type=pa.date32()),
        }
    )


def test_conform_unifies_batches_with_different_integer_widths() -> None:
    schema = schema_from_description(DESCRIPTION)
    a = conform(_batch(pa.int8(), [1, 2]), schema)
    b = conform(_batch(pa.int32(), [70000]), schema)
    assert a.schema == b.schema == schema


class FakeCursor:
    def __init__(self, batches: list[pa.Table]) -> None:
        self.batches = batches
        self.description = DESCRIPTION
        self.executed: list[str] = []

    def execute(self, sql: str) -> None:
        self.executed.append(sql)

    def fetch_arrow_batches(self) -> Any:
        yield from self.batches


def test_export_query_streams_batches_into_one_parquet(tmp_path: Path) -> None:
    store = LocalStorage(tmp_path)
    cur = FakeCursor([_batch(pa.int8(), [1, 2]), _batch(pa.int16(), [300])])
    rows, size, columns = export_query(cur, "select ...", store, "serving/x/provider_risk.parquet")
    assert rows == 3 and size > 0 and columns[0] == "npi"
    table = pq.read_table(io.BytesIO(store.read_bytes("serving/x/provider_risk.parquet")))
    assert table.num_rows == 3 and table.column("rank").to_pylist() == [1, 2, 300]


def test_export_of_an_empty_result_still_has_the_schema(tmp_path: Path) -> None:
    store = LocalStorage(tmp_path)
    rows, _, _ = export_query(FakeCursor([]), "select ...", store, "serving/x/empty.parquet")
    table = pq.read_table(io.BytesIO(store.read_bytes("serving/x/empty.parquet")))
    assert rows == 0 and table.num_rows == 0 and "rank" in table.schema.names


def test_manifest_round_trip_and_latest_pointer(tmp_path: Path) -> None:
    store = LocalStorage(tmp_path)
    m = ExportManifest("20261215T100000Z-abcd1234", "2026-12-15T10:00:00+00:00", "abcd1234")
    m.tables["provider_risk"] = ExportedTable("provider_risk", "k", "u", 3, 10, ["npi"])
    write_manifest(store, m)
    assert read_manifest(store) == m
    assert read_manifest(store, m.export_id) == m


def test_postgres_types_and_ddl() -> None:
    schema = schema_from_description(DESCRIPTION)
    spec = SERVING_TABLES["provider_risk"]
    assert pg_type(schema.field("reasons"), spec.json_columns) == "jsonb"
    assert pg_type(schema.field("scored_at")) == "timestamptz"
    assert pg_type(schema.field("rank")) == "bigint"
    ddl = create_table_sql("provider_risk__new", schema, spec)
    assert '"reasons" jsonb' in ddl and '"currently_excluded" boolean' in ddl
    plan = index_plan("provider_risk", spec)
    assert 'primary key ("npi")' in plan.build[0]
    assert len(plan.build) == 1 + len(spec.indexes) + len(spec.trgm_columns) == len(plan.rename)
    assert any("gin_trgm_ops" in b for b in plan.build)
    assert '"provider_risk_ix0"' in plan.rename[1]


def test_csv_chunks_write_nulls_empty_and_json_quoted() -> None:
    schema = schema_from_description(DESCRIPTION)
    table = conform(_batch(pa.int8(), [1]), schema)
    text = b"".join(csv_chunks(table.to_batches())).decode()
    assert text.startswith('"100",1,0.5,99,"[{""feature"": ""x""}]",2026-12-15 10:00:00')
    assert text.rstrip().endswith(",false,")  # NULL date -> empty field


# ---------------------------------------------------------------------------
# Postgres integration (needs `make pg-up`; skipped otherwise)
# ---------------------------------------------------------------------------
def _pg() -> Any:
    psycopg = pytest.importorskip("psycopg")
    settings = Settings()
    if not settings.postgres_host:
        pytest.skip("POSTGRES_HOST not set")
    try:
        conn = psycopg.connect(
            host=settings.postgres_host,
            port=settings.postgres_port,
            dbname=settings.postgres_db,
            user=settings.postgres_user,
            password=settings.postgres_password,
            connect_timeout=2,
            autocommit=True,
        )
    except Exception as e:  # pragma: no cover - depends on the machine
        pytest.skip(f"no local Postgres: {e}")
    return settings, conn


def _export(store: LocalStorage, export_id: str, npis: list[str]) -> ExportManifest:
    key = f"serving/{export_id}/provider_risk.parquet"
    table = pa.table(
        {
            "npi": npis,
            "rank": list(range(1, len(npis) + 1)),
            "tier": ["high"] + ["low"] * (len(npis) - 1),
            "state": ["TX"] * len(npis),
            "specialty": ["Cardiology"] * len(npis),
            "reasons": ['[{"feature": "pay_z", "sentence": "Pay was high."}]'] * len(npis),
        }
    )
    buf = io.BytesIO()
    pq.write_table(table, buf)
    store.write_bytes(key, buf.getvalue())
    m = ExportManifest(export_id, "now", "run")
    m.tables["provider_risk"] = ExportedTable(
        "provider_risk", key, store.uri(key), len(npis), 0, []
    )
    return m


def test_postgres_swap_load_and_failed_load_keeps_the_old_table(tmp_path: Path) -> None:
    settings, conn = _pg()
    schema = f"test_serving_{uuid.uuid4().hex[:8]}"
    store = LocalStorage(tmp_path)
    try:
        first = _export(store, "e1", ["1", "2", "3"])
        load_export(settings, store, first, conn=conn, pg_schema=schema)
        second = _export(store, "e2", ["4", "5"])  # a second swap reuses the index names
        load_export(settings, store, second, conn=conn, pg_schema=schema)
        with conn.cursor() as cur:
            cur.execute(
                f"select npi, reasons->0->>'feature' from \"{schema}\".provider_risk order by 1"
            )
            assert cur.fetchall() == [("4", "pay_z"), ("5", "pay_z")]
            cur.execute(
                "select indexname from pg_indexes where schemaname = %s order by 1", (schema,)
            )
            names = [r[0] for r in cur.fetchall()]
            assert "provider_risk_pkey" in names and not any("__new" in n for n in names)

        broken = _export(store, "e3", ["7", "7"])  # duplicate key: the load must fail
        with pytest.raises(Exception, match="unique|duplicate"):
            load_export(settings, store, broken, conn=conn, pg_schema=schema)
        with conn.cursor() as cur:
            cur.execute(f'select count(*) from "{schema}".provider_risk')
            assert cur.fetchone()[0] == 2  # the old table is still there
            cur.execute(f'select export_id from "{schema}".export_log order by loaded_at')
            assert [r[0] for r in cur.fetchall()] == ["e1", "e2"]
    finally:
        with conn.cursor() as cur:
            cur.execute(f'drop schema if exists "{schema}" cascade')
        conn.close()
