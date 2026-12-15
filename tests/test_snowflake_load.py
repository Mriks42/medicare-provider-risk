from __future__ import annotations

import pytest

from mpr_pipeline.snowflake_load import (
    EXTERNAL_RAW_STAGE,
    build_copy_sql,
    build_put_sql,
    build_remove_sql,
    ensure_raw_table,
    rows_loaded,
    sf_ident,
    sql_literal,
    stage_location,
)


class FakeCursor:
    def __init__(self, existing_columns=(), copy_result=None):
        self.sql: list[str] = []
        self._existing = existing_columns
        self._copy = copy_result
        self.description = None
        self._rows: list[tuple] = []

    def execute(self, sql, params=None):
        self.sql.append(sql)
        if sql.startswith("SHOW COLUMNS"):
            self._rows = [("T", "RAW", c, "{}") for c in self._existing]
        elif sql.startswith("COPY INTO") and self._copy is not None:
            self.description, self._rows = self._copy

    def fetchall(self):
        return self._rows


def test_identifiers_and_literals():
    assert sf_ident("Rndrng_NPI") == "RNDRNG_NPI"
    assert sf_ident("Bene CC (pct)") == "BENE_CC__PCT_"
    assert sf_ident("2nd") == "_2ND"
    assert sql_literal("O'Brien") == "'O''Brien'"
    assert sql_literal(None) == "NULL"
    assert sql_literal(2023) == "2023"


def test_stage_location():
    key = "raw/leie/release=2026-12-10/UPDATED.parquet"
    assert stage_location(key) == (
        "@MPR.RAW.LANDING_STAGE/leie/release=2026-12-10/",
        "UPDATED.parquet",
    )
    assert (
        stage_location(key, EXTERNAL_RAW_STAGE)[0]
        == "@MPR.RAW.S3_RAW_STAGE/leie/release=2026-12-10/"
    )
    with pytest.raises(ValueError):
        stage_location("serving/x.parquet")


def test_put_and_remove_target_the_same_staged_file():
    key = "raw/cms_by_provider/year=2023/release=2025-09-09/data.parquet"
    assert build_put_sql(key) == (
        "PUT 'file://data.parquet' "
        "'@MPR.RAW.LANDING_STAGE/cms_by_provider/year=2023/release=2025-09-09/' "
        "AUTO_COMPRESS = FALSE OVERWRITE = TRUE"
    )
    assert build_remove_sql(key) == (
        "REMOVE '@MPR.RAW.LANDING_STAGE/cms_by_provider/year=2023/release=2025-09-09/data.parquet'"
    )


def test_copy_sql_maps_columns_and_lineage():
    sql = build_copy_sql(
        "MPR.RAW.CMS_BY_PROVIDER",
        "raw/cms_by_provider/year=2023/release=2025-09-09/data.parquet",
        ["Rndrng_NPI", "Tot_Benes"],
        {"DATA_YEAR": 2023, "_RELEASE": "2025-09-09"},
        source_url="https://data.cms.gov/x.csv",
        run_id="run-1",
    )
    assert sql.startswith(
        "COPY INTO MPR.RAW.CMS_BY_PROVIDER (RNDRNG_NPI, TOT_BENES, DATA_YEAR, _RELEASE, "
        "_SOURCE_URL, _FILE, _LOADED_AT, _RUN_ID)"
    )
    assert '$1:"Rndrng_NPI"::VARCHAR' in sql
    assert "2023, '2025-09-09', 'https://data.cms.gov/x.csv', METADATA$FILENAME" in sql
    assert "FROM @MPR.RAW.LANDING_STAGE/cms_by_provider/year=2023/release=2025-09-09/)" in sql
    assert "FILES = ('data.parquet')" in sql
    assert "ON_ERROR = ABORT_STATEMENT" in sql


def test_ensure_table_adds_new_source_columns():
    cur = FakeCursor(existing_columns=["RNDRNG_NPI", "DATA_YEAR"])
    added = ensure_raw_table(
        cur,
        "MPR.RAW.CMS_BY_PROVIDER",
        ["Rndrng_NPI", "Bene_CC_PH_Asthma_V2_Pct"],
        {"DATA_YEAR": "NUMBER"},
    )
    assert added == ["BENE_CC_PH_ASTHMA_V2_PCT"]
    assert cur.sql[0].startswith("CREATE TABLE IF NOT EXISTS MPR.RAW.CMS_BY_PROVIDER (")
    assert (
        cur.sql[-1]
        == "ALTER TABLE MPR.RAW.CMS_BY_PROVIDER ADD COLUMN BENE_CC_PH_ASTHMA_V2_PCT VARCHAR"
    )


def test_rows_loaded_sums_copy_result():
    desc = [("file",), ("status",), ("rows_parsed",), ("rows_loaded",)]
    cur = FakeCursor(
        copy_result=(desc, [("a.parquet", "LOADED", 5, 5), ("b.parquet", "LOADED", 7, 7)])
    )
    cur.execute("COPY INTO t")
    assert rows_loaded(cur) == 12

    empty = FakeCursor(copy_result=([("status",)], [("Copy executed with 0 files processed.",)]))
    empty.execute("COPY INTO t")
    assert rows_loaded(empty) == 0
