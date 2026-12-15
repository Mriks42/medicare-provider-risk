"""NPI Registry response cache: the lake (S3) keeps every response, Snowflake indexes them.

- Start of a run: every cached response is read from Snowflake in one query (fast).
- A key missing there is looked up in the lake (a run that crashed before flushing to
  Snowflake still never pays for the same API call twice).
- A new response is written to the lake at once and to Snowflake in batches.

Lake layout: raw/npi_registry_cache/<first 2 chars of key>/<key>.json
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from mpr_common.storage import Storage

CACHE_PREFIX = "raw/npi_registry_cache"
CACHE_TABLE = "MPR.RAW.NPI_REGISTRY_CACHE"
CACHE_COLUMNS: dict[str, str] = {
    "query_key": "VARCHAR",
    "params": "VARCHAR",
    "response": "VARCHAR",
    "result_count": "NUMBER",
    "has_errors": "BOOLEAN",
    "storage_key": "VARCHAR",
    "fetched_at": "TIMESTAMP_TZ",
    "run_id": "VARCHAR",
}
LOAD_CACHE_SQL = f"""
select query_key, response
from {CACHE_TABLE}
qualify row_number() over (partition by query_key order by fetched_at desc) = 1
"""


def cache_key_path(key: str) -> str:
    return f"{CACHE_PREFIX}/{key[:2]}/{key}.json"


class LakeSnowflakeCache:
    def __init__(
        self,
        store: Storage,
        preloaded: dict[str, dict[str, Any]],
        *,
        run_id: str,
        flush_rows: Callable[[list[dict[str, Any]]], None],
        batch_size: int = 200,
    ) -> None:
        self._store = store
        self._entries = dict(preloaded)
        self._run_id = run_id
        self._flush_rows = flush_rows
        self._batch_size = batch_size
        self._pending: list[dict[str, Any]] = []
        self.lake_hits = 0
        self.rows_flushed = 0

    def __len__(self) -> int:
        return len(self._entries)

    def get(self, key: str) -> dict[str, Any] | None:
        if key in self._entries:
            return self._entries[key]
        path = cache_key_path(key)
        if not self._store.exists(path):
            return None
        doc = json.loads(self._store.read_bytes(path))
        self.lake_hits += 1
        self._remember(key, doc["params"], doc["response"], doc["fetched_at"], path)
        return self._entries[key]

    def put(self, key: str, params: dict[str, str], payload: dict[str, Any]) -> None:
        fetched_at = datetime.now(UTC).isoformat()
        path = cache_key_path(key)
        doc = {"query_key": key, "params": params, "fetched_at": fetched_at, "response": payload}
        self._store.write_bytes(path, json.dumps(doc).encode(), "application/json")
        self._remember(key, params, payload, fetched_at, path)

    def _remember(
        self,
        key: str,
        params: dict[str, str],
        payload: dict[str, Any],
        fetched_at: str,
        path: str,
    ) -> None:
        self._entries[key] = payload
        self._pending.append(
            {
                "query_key": key,
                "params": json.dumps(params, sort_keys=True),
                "response": json.dumps(payload),
                "result_count": len(payload.get("results") or []),
                "has_errors": bool(payload.get("Errors")),
                "storage_key": path,
                "fetched_at": fetched_at,
                "run_id": self._run_id,
            }
        )
        if len(self._pending) >= self._batch_size:
            self.flush()

    def flush(self) -> None:
        if not self._pending:
            return
        rows, self._pending = self._pending, []
        self._flush_rows(rows)
        self.rows_flushed += len(rows)
