"""Where checked SQL runs.

SnowflakeAgentBackend: as MPR_AGENT_SVC with role AGENT_READER on warehouse MPR_AGENT_WH, default
schema MPR.AGENT. Snowflake enforces the 30-second limit on the user and the warehouse; the
session sets it again, and the client waits no longer either. At most limit + 1 rows are fetched.

DuckDBAgentBackend: the same views built by dbt-duckdb on the CI fixtures (tests, and a possible
fallback after the Snowflake trial); the checked Snowflake SQL is translated by sqlglot.

Credits: an X-Small warehouse burns 1 credit per hour while running, billed per second with a
60-second minimum each time it resumes. Per query we can only estimate (elapsed time); the
warehouse's metered credits are the real number (data health page).
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Protocol

from mpr_ai.ask.safety import to_dialect
from mpr_common.settings import Settings

XS_CREDITS_PER_HOUR = Decimal(1)
KEY_ENV = "SNOWFLAKE_AGENT_PRIVATE_KEY"


@dataclass
class QueryResult:
    columns: list[str]
    rows: list[list[Any]]
    truncated: bool
    elapsed_ms: int
    query_id: str | None = None
    credits_est: Decimal = Decimal(0)


class AgentBackend(Protocol):
    dialect: str
    name: str

    def run(self, sql: str, *, limit: int, tag: str) -> QueryResult: ...


def jsonable(value: Any) -> Any:
    """Rows go into the job's JSON result: dates as ISO text, decimals as floats."""
    if isinstance(value, Decimal):
        return (
            int(value)
            if value == value.to_integral_value() and abs(value) < 2**53
            else float(value)
        )
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, bytes):
        return value.hex()
    return value


class SnowflakeAgentBackend:
    dialect = "snowflake"
    name = "snowflake"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._conn: Any = None

    @staticmethod
    def configured(settings: Settings) -> bool:
        key_ok = bool(os.environ.get(KEY_ENV, "").strip()) or os.path.isfile(
            settings.snowflake_agent_private_key_path
        )
        return bool(settings.snowflake_account) and key_ok

    def _private_key(self) -> dict[str, Any]:
        """The key from SNOWFLAKE_AGENT_PRIVATE_KEY (ECS secret in AWS), else the key file."""
        pem = os.environ.get(KEY_ENV, "").strip()
        passphrase = self.settings.snowflake_agent_private_key_passphrase or None
        if pem:
            from cryptography.hazmat.primitives import serialization

            key = serialization.load_pem_private_key(
                pem.encode(), password=passphrase.encode() if passphrase else None
            )
            der = key.private_bytes(
                serialization.Encoding.DER,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
            return {"private_key": der}
        return {
            "private_key_file": self.settings.snowflake_agent_private_key_path,
            "private_key_file_pwd": passphrase,
        }

    def _connect(self) -> Any:
        import snowflake.connector

        s = self.settings
        return snowflake.connector.connect(
            account=s.snowflake_account,
            user=s.snowflake_agent_user,
            role=s.snowflake_agent_role,
            warehouse=s.snowflake_agent_warehouse,
            database=s.snowflake_database,
            schema="AGENT",
            login_timeout=30,
            network_timeout=s.ask_timeout_seconds + 30,
            client_session_keep_alive=False,
            session_parameters={
                "STATEMENT_TIMEOUT_IN_SECONDS": s.ask_timeout_seconds,
                "QUERY_TAG": "mpr:ask",
                "TIMEZONE": "UTC",
            },
            **self._private_key(),
        )

    def run(self, sql: str, *, limit: int, tag: str) -> QueryResult:
        if self._conn is None or self._conn.is_closed():
            self._conn = self._connect()
        cur = self._conn.cursor()
        try:
            cur.execute("ALTER SESSION SET QUERY_TAG = %s", (tag[:2000],))
            started = time.perf_counter()
            cur.execute(sql, timeout=self.settings.ask_timeout_seconds)
            rows = cur.fetchmany(limit + 1)
            elapsed = time.perf_counter() - started
            columns = [d[0].lower() for d in cur.description or []]
            query_id = cur.sfqid
        finally:
            cur.close()
        credits = (Decimal(str(elapsed)) / Decimal(3600) * XS_CREDITS_PER_HOUR).quantize(
            Decimal("0.000001")
        )
        return QueryResult(
            columns=columns,
            rows=[[jsonable(v) for v in r] for r in rows[:limit]],
            truncated=len(rows) > limit,
            elapsed_ms=int(elapsed * 1000),
            query_id=query_id,
            credits_est=credits,
        )

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None


class DuckDBAgentBackend:
    """The AGENT views in a dbt-duckdb database (read-only connection)."""

    dialect = "duckdb"
    name = "duckdb"

    def __init__(self, path: str, *, cwd: str | None = None, read_only: bool = True) -> None:
        self.path = path
        self.cwd = cwd  # the CI views read fixtures/*.csv by relative path (dbt/)
        # Tests open it read-write: DuckDB refuses a second connection with a different
        # configuration, and dbt-duckdb keeps its own (read-write) connection open in-process.
        self.read_only = read_only

    def run(self, sql: str, *, limit: int, tag: str) -> QueryResult:
        import duckdb

        translated = to_dialect(sql, "duckdb")
        previous = os.getcwd()
        if self.cwd:
            os.chdir(self.cwd)
        try:
            conn = duckdb.connect(self.path, read_only=self.read_only)
            try:
                started = time.perf_counter()
                cur = conn.execute(translated)
                rows = cur.fetchmany(limit + 1)
                elapsed = time.perf_counter() - started
                columns = [d[0].lower() for d in cur.description or []]
            finally:
                conn.close()
        finally:
            os.chdir(previous)
        return QueryResult(
            columns=columns,
            rows=[[jsonable(v) for v in r] for r in rows[:limit]],
            truncated=len(rows) > limit,
            elapsed_ms=int(elapsed * 1000),
        )
