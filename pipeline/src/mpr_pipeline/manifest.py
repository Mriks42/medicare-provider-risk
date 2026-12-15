"""Ingest manifest: one row per source file and release, in Snowflake OPS.INGEST_MANIFEST.

It makes ingestion idempotent (files already stored or loaded are skipped) and records the URL,
release date, checksum and row counts of every file. A JSON copy sits next to each file in storage,
so the record survives even without Snowflake.
"""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from contextlib import ExitStack, suppress
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import Enum, StrEnum
from typing import Any

MANIFEST_TABLE = "MPR.OPS.INGEST_MANIFEST"


class Status(StrEnum):
    DOWNLOADED = "downloaded"  # stored in the lake, not yet in Snowflake
    LOADED = "loaded"  # stored and loaded into a RAW table
    ARCHIVED = "archived"  # stored only (documents such as the record layout PDF)


class Action(StrEnum):
    DOWNLOAD = "download"
    LOAD_ONLY = "load_only"
    SKIP = "skip"


@dataclass
class ManifestEntry:
    source: str
    item: str
    release: str
    source_url: str = ""
    release_date: str | None = None
    http_last_modified: str | None = None
    storage_uri: str = ""
    stage_path: str = ""
    sha256: str = ""
    bytes: int = 0
    rows_source: int | None = None
    rows_expected: int | None = None
    rows_loaded: int | None = None
    target_table: str = ""
    status: str = Status.DOWNLOADED
    downloaded_at: str | None = None
    loaded_at: str | None = None
    run_id: str = ""
    details: dict[str, Any] = field(default_factory=dict)

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2, sort_keys=True, default=str)


def now_utc() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def plan_action(existing: ManifestEntry | None, *, needs_load: bool = True) -> Action:
    """Decide what to do with a source file, given what the manifest already knows about it."""
    if existing is None:
        return Action.DOWNLOAD
    if existing.status in (Status.LOADED, Status.ARCHIVED):
        return Action.SKIP
    if existing.status == Status.DOWNLOADED:
        return Action.LOAD_ONLY if needs_load else Action.SKIP
    return Action.DOWNLOAD


def bind_params(entry: ManifestEntry) -> dict[str, Any]:
    """Plain values the Snowflake connector can bind: enums become strings, details become JSON."""
    params = {k: (v.value if isinstance(v, Enum) else v) for k, v in asdict(entry).items()}
    params["details"] = json.dumps(entry.details, default=str)
    return params


class ManifestStore(ABC):
    @abstractmethod
    def get(self, source: str, item: str, release: str) -> ManifestEntry | None: ...

    @abstractmethod
    def upsert(self, entry: ManifestEntry) -> None: ...

    @abstractmethod
    def pending_loads(self, source: str) -> list[ManifestEntry]: ...


class InMemoryManifestStore(ManifestStore):
    def __init__(self) -> None:
        self._rows: dict[tuple[str, str, str], ManifestEntry] = {}

    def get(self, source: str, item: str, release: str) -> ManifestEntry | None:
        return self._rows.get((source, item, release))

    def upsert(self, entry: ManifestEntry) -> None:
        self._rows[(entry.source, entry.item, entry.release)] = entry

    def pending_loads(self, source: str) -> list[ManifestEntry]:
        return sorted(
            (
                e
                for e in self._rows.values()
                if e.source == source and e.status == Status.DOWNLOADED
            ),
            key=lambda e: (e.item, e.release),
        )


_COLUMNS = [
    ("SOURCE", "VARCHAR NOT NULL"),
    ("ITEM", "VARCHAR NOT NULL"),
    ("RELEASE", "VARCHAR NOT NULL"),
    ("SOURCE_URL", "VARCHAR"),
    ("RELEASE_DATE", "DATE"),
    ("HTTP_LAST_MODIFIED", "VARCHAR"),
    ("STORAGE_URI", "VARCHAR"),
    ("STAGE_PATH", "VARCHAR"),
    ("SHA256", "VARCHAR"),
    ("BYTES", "NUMBER"),
    ("ROWS_SOURCE", "NUMBER"),
    ("ROWS_EXPECTED", "NUMBER"),
    ("ROWS_LOADED", "NUMBER"),
    ("TARGET_TABLE", "VARCHAR"),
    ("STATUS", "VARCHAR"),
    ("DOWNLOADED_AT", "TIMESTAMP_TZ"),
    ("LOADED_AT", "TIMESTAMP_TZ"),
    ("RUN_ID", "VARCHAR"),
    ("DETAILS", "VARIANT"),
]
_FIELDS = [c.lower() for c, _ in _COLUMNS]


class SnowflakeManifestStore(ManifestStore):
    """Manifest backed by MPR.OPS.INGEST_MANIFEST.

    `connect` returns a context-managed connection. One connection is opened lazily and reused
    for the life of the store (key-pair login costs about a second, so per-call connections add
    minutes to a run). It is closed by close(), at the end of a `with` block, or when the store is
    garbage-collected at the end of the asset.
    """

    def __init__(self, connect: Any) -> None:
        self._connect = connect
        self._ensured = False
        self._stack: ExitStack | None = None
        self._conn: Any = None

    def __enter__(self) -> SnowflakeManifestStore:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def __del__(self) -> None:
        with suppress(Exception):  # best effort during interpreter shutdown
            self.close()

    def close(self) -> None:
        if self._stack is not None:
            self._stack.close()
        self._stack = None
        self._conn = None

    def _cursor(self) -> Any:
        if self._conn is None:
            self._stack = ExitStack()
            self._conn = self._stack.enter_context(self._connect())
        cur = self._conn.cursor()
        self._ensure(cur)
        return cur

    def _ensure(self, cur: Any) -> None:
        if self._ensured:
            return
        cols = ", ".join(f"{name} {typ}" for name, typ in _COLUMNS)
        cur.execute(
            f"CREATE TABLE IF NOT EXISTS {MANIFEST_TABLE} ({cols}, "
            "CONSTRAINT PK_INGEST_MANIFEST PRIMARY KEY (SOURCE, ITEM, RELEASE))"
        )
        self._ensured = True

    def _row_to_entry(self, row: dict[str, Any]) -> ManifestEntry:
        values = {k.lower(): v for k, v in row.items()}
        details = values.get("details")
        values["details"] = json.loads(details) if isinstance(details, str) else (details or {})
        for key in ("release_date", "downloaded_at", "loaded_at"):
            if values.get(key) is not None:
                values[key] = values[key].isoformat()
        return ManifestEntry(**{k: values.get(k) for k in _FIELDS if k in values})  # type: ignore[arg-type]

    def get(self, source: str, item: str, release: str) -> ManifestEntry | None:
        cur = self._cursor()
        cur.execute(
            f"SELECT * FROM {MANIFEST_TABLE} WHERE SOURCE = %s AND ITEM = %s AND RELEASE = %s",
            (source, item, release),
        )
        names = [d[0] for d in cur.description]
        row = cur.fetchone()
        return self._row_to_entry(dict(zip(names, row, strict=True))) if row else None

    def upsert(self, entry: ManifestEntry) -> None:
        params = bind_params(entry)
        select = ", ".join(
            f"PARSE_JSON(%({f})s) AS DETAILS" if f == "details" else f"%({f})s AS {f.upper()}"
            for f in _FIELDS
        )
        keys = ("SOURCE", "ITEM", "RELEASE")
        updates = ", ".join(f"t.{c} = s.{c}" for c, _ in _COLUMNS if c not in keys)
        cols = ", ".join(c for c, _ in _COLUMNS)
        vals = ", ".join(f"s.{c}" for c, _ in _COLUMNS)
        sql = (
            f"MERGE INTO {MANIFEST_TABLE} t USING (SELECT {select}) s "
            "ON t.SOURCE = s.SOURCE AND t.ITEM = s.ITEM AND t.RELEASE = s.RELEASE "
            f"WHEN MATCHED THEN UPDATE SET {updates} "
            f"WHEN NOT MATCHED THEN INSERT ({cols}) VALUES ({vals})"
        )
        self._cursor().execute(sql, params)

    def pending_loads(self, source: str) -> list[ManifestEntry]:
        cur = self._cursor()
        cur.execute(
            f"SELECT * FROM {MANIFEST_TABLE} WHERE SOURCE = %s AND STATUS = %s ORDER BY ITEM, RELEASE",
            (source, Status.DOWNLOADED.value),
        )
        names = [d[0] for d in cur.description]
        rows = cur.fetchall()
        return [self._row_to_entry(dict(zip(names, r, strict=True))) for r in rows]
