from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

FIXTURES = Path(__file__).parent / "fixtures"
REPO = Path(__file__).resolve().parents[1]
DBT_DIR = REPO / "dbt"
SERVING_TABLES = [
    "provider_risk",
    "provider_scores",
    "provider_years",
    "peer_groups",
    "model_info",
    "data_freshness",
    "pipeline_runs",
    "dbt_results",
    "live_check",
    "live_check_providers",
    "feature_drift",
    "guidance_docs",
    "guidance_chunks",
]


@pytest.fixture
def fixtures() -> Path:
    return FIXTURES


def _clear_caches() -> None:
    from mpr_common import db, settings

    settings.get_settings.cache_clear()
    db.get_engine.cache_clear()
    db._session_factory.cache_clear()


def _build_ci_serving(workdir: Path) -> Path:
    """dbt build on the synthetic CI fixtures (dbt-duckdb), in a temp target dir so dbt/target
    (Dagster's Snowflake manifest) is never touched. Returns the DuckDB file."""
    from dbt.cli.main import dbtRunner

    duckdb_path = workdir / "ci.duckdb"
    cwd = Path.cwd()
    os.environ["DBT_DUCKDB_PATH"] = str(duckdb_path)
    try:
        os.chdir(DBT_DIR)  # the CI sources read fixtures/... relative to the working directory
        result = dbtRunner().invoke(
            [
                "build",
                "--target", "ci",
                "--profiles-dir", ".",
                "--target-path", str(workdir / "target"),
                "--log-path", str(workdir / "logs"),
                "--quiet",
            ]
        )  # fmt: skip
    finally:
        os.chdir(cwd)
        os.environ.pop("DBT_DUCKDB_PATH", None)
    if not result.success:
        raise RuntimeError(f"dbt ci build failed: {result.exception}")
    return duckdb_path


@pytest.fixture(scope="session")
def app_db(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, Any]]:
    """A throwaway Postgres database with the app schema (Alembic) and the serving tables built
    by dbt from the CI fixtures and loaded by the real loader. Skips without a local Postgres."""
    psycopg = pytest.importorskip("psycopg")
    duckdb = pytest.importorskip("duckdb")
    import pyarrow.parquet as pq

    from mpr_common.settings import Settings

    base = Settings()
    if not base.postgres_host:
        pytest.skip("POSTGRES_HOST not set")
    try:
        admin = psycopg.connect(
            host=base.postgres_host,
            port=base.postgres_port,
            dbname=base.postgres_db,
            user=base.postgres_user,
            password=base.postgres_password,
            connect_timeout=2,
            autocommit=True,
        )
    except Exception as e:  # pragma: no cover - depends on the machine
        pytest.skip(f"no local Postgres: {e}")
    name = f"mpr_test_{uuid.uuid4().hex[:8]}"
    admin.execute(f'create database "{name}"')
    work = tmp_path_factory.mktemp("app_db")
    mp = pytest.MonkeyPatch()
    mp.setenv("POSTGRES_DB", name)
    mp.setenv("STORAGE_BACKEND", "local")  # .env says s3: never write test exports to the lake
    mp.setenv("LOCAL_DATA_DIR", str(work / "data"))
    mp.setenv("MASK_PROVIDER_NAMES", "false")
    mp.setenv("ANTHROPIC_API_KEY", "")  # tests never call the real LLM (FakeLLM instead)
    mp.setenv("JWT_SECRET", "test-secret-" + "x" * 40)
    _clear_caches()
    try:
        from mpr_api.cli import migrate
        from mpr_common.settings import get_settings
        from mpr_common.storage import LocalStorage
        from mpr_pipeline.postgres_load import load_export
        from mpr_pipeline.serving_export import ExportedTable, ExportManifest

        migrate()
        duckdb_path = _build_ci_serving(work)
        store = LocalStorage(work / "lake")
        manifest = ExportManifest("test-export", "now", "test-run")
        cwd = Path.cwd()
        try:
            os.chdir(DBT_DIR)  # the serving views read fixtures/*.csv by relative path
            # same settings as the connection dbt-duckdb keeps open in this process (not read-only)
            duck = duckdb.connect(str(duckdb_path))
            for table in SERVING_TABLES:
                key = f"serving/test-export/{table}.parquet"
                path = work / "lake" / key
                path.parent.mkdir(parents=True, exist_ok=True)
                # lowercase names, as the Snowflake export writes them (DuckDB keeps the case of
                # the fixture CSV headers, e.g. NPI)
                data = duck.sql(f"select * from SERVING.{table}").to_arrow_table()
                pq.write_table(data.rename_columns([c.lower() for c in data.column_names]), path)
                manifest.tables[table] = ExportedTable(table, key, store.uri(key), 0, 0, [])
            duck.close()
        finally:
            os.chdir(cwd)
        load_export(get_settings(), store, manifest)
        yield {"database": name, "work": work}
    finally:
        from mpr_common.db import get_engine

        get_engine().dispose()
        mp.undo()
        _clear_caches()
        admin.execute(f'drop database if exists "{name}" with (force)')
        admin.close()
