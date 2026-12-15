"""NPI Registry response cache (lake + Snowflake index) and the small-table Snowflake writer."""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from mpr_common.storage import LocalStorage
from mpr_pipeline.matching.cache import LakeSnowflakeCache, cache_key_path
from mpr_pipeline.snowflake_write import copy_sql, create_table_sql, parquet_bytes, write_rows


def make_cache(
    tmp_path: Path, preloaded: dict[str, Any] | None = None, batch: int = 2
) -> tuple[LakeSnowflakeCache, list[list[dict[str, Any]]], LocalStorage]:
    store = LocalStorage(tmp_path)
    flushed: list[list[dict[str, Any]]] = []
    cache = LakeSnowflakeCache(
        store, preloaded or {}, run_id="r1", flush_rows=flushed.append, batch_size=batch
    )
    return cache, flushed, store


def test_preloaded_entries_are_served_without_touching_the_lake(tmp_path: Path) -> None:
    cache, flushed, _ = make_cache(tmp_path, {"k1": {"results": []}})
    assert cache.get("k1") == {"results": []}
    assert cache.get("missing") is None
    assert cache.lake_hits == 0 and flushed == []


def test_put_writes_the_lake_and_flushes_snowflake_in_batches(tmp_path: Path) -> None:
    cache, flushed, store = make_cache(tmp_path, batch=2)
    cache.put("abcd", {"last_name": "A"}, {"results": [{"number": "1"}]})
    assert store.exists(cache_key_path("abcd")) and flushed == []
    cache.put("abce", {"last_name": "B"}, {"Errors": [{"description": "x"}]})
    assert len(flushed) == 1 and [r["query_key"] for r in flushed[0]] == ["abcd", "abce"]
    assert flushed[0][0]["result_count"] == 1 and flushed[0][1]["has_errors"] is True
    doc = json.loads(store.read_bytes(cache_key_path("abcd")))
    assert doc["params"] == {"last_name": "A"} and doc["response"]["results"][0]["number"] == "1"


def test_lake_copy_is_used_when_snowflake_missed_it(tmp_path: Path) -> None:
    first, _, _ = make_cache(tmp_path)
    first.put("abcd", {"last_name": "A"}, {"results": []})  # a run that crashed before flushing
    second, flushed, _ = make_cache(tmp_path, batch=100)
    assert second.get("abcd") == {"results": []}
    assert second.lake_hits == 1
    second.flush()
    assert [r["query_key"] for r in flushed[0]] == ["abcd"]  # now indexed in Snowflake too


def test_create_and_copy_sql() -> None:
    cols = {"query_key": "VARCHAR", "result_count": "NUMBER"}
    assert create_table_sql("MPR.RAW.T", cols) == (
        "CREATE TABLE IF NOT EXISTS MPR.RAW.T (QUERY_KEY VARCHAR, RESULT_COUNT NUMBER)"
    )
    assert create_table_sql("MPR.RAW.T", cols, replace=True).startswith("CREATE OR REPLACE TABLE")
    sql = copy_sql("MPR.RAW.T", cols, "@MPR.RAW.LANDING_STAGE/_writes/t/", "f.parquet")
    assert '$1:"query_key"::VARCHAR, $1:"result_count"::NUMBER' in sql
    assert "FILES = ('f.parquet')" in sql and "ON_ERROR = ABORT_STATEMENT" in sql


def test_parquet_bytes_writes_every_value_as_text() -> None:
    data = parquet_bytes(["a", "b", "c"], [{"a": True, "b": 3, "c": None}])
    table = pq.read_table(io.BytesIO(data))
    assert table.to_pylist() == [{"a": "true", "b": "3", "c": None}]


class RecordingCursor:
    def __init__(self, rows_loaded: int) -> None:
        self.sql: list[str] = []
        self.description: list[tuple[str]] = []
        self._rows_loaded = rows_loaded

    def execute(self, sql: str, **kwargs: Any) -> None:
        self.sql.append(sql)
        self.description = [("file",), ("rows_loaded",)] if sql.startswith("COPY") else []

    def fetchall(self) -> list[tuple[Any, ...]]:
        return [("f.parquet", self._rows_loaded)]


def test_write_rows_puts_copies_and_always_removes_the_staged_file() -> None:
    cur = RecordingCursor(rows_loaded=2)
    n = write_rows(cur, "MPR.OPS.T", {"a": "VARCHAR"}, [{"a": "x"}, {"a": "y"}])
    assert n == 2
    kinds = [s.split()[0] for s in cur.sql]
    assert kinds[0] == "CREATE" and "PUT" in kinds and "COPY" in kinds and kinds[-1] == "REMOVE"


def test_write_rows_with_no_rows_only_creates_the_table() -> None:
    cur = RecordingCursor(rows_loaded=0)
    assert write_rows(cur, "MPR.OPS.T", {"a": "VARCHAR"}, []) == 0
    assert len(cur.sql) == 1 and cur.sql[0].startswith("CREATE TABLE IF NOT EXISTS")
