"""Monitoring rules, the live-check SQL, dbt results, credit estimates and the key hand-off."""

from __future__ import annotations

import os
import stat
import tempfile
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from mpr_common.settings import KEY_ENV, get_settings, materialize_private_key
from mpr_pipeline.monitoring import (
    dbt_result_rows,
    expected_supplement_month,
    leie_status,
    live_check_insert_sql,
)
from mpr_pipeline.run import allocate_hours, warehouse_seconds


def test_expected_supplement_month_allows_ten_days_after_the_month() -> None:
    assert expected_supplement_month(date(2026, 12, 15)) == "2026-11"
    assert expected_supplement_month(date(2026, 12, 8)) == "2026-10"
    assert expected_supplement_month(date(2027, 1, 20)) == "2026-12"


def test_leie_is_stale_after_45_days() -> None:
    today = date(2026, 12, 15)
    assert leie_status("2026-12-10", today) == "ok"
    assert leie_status("2026-10-01", today) == "stale"
    assert leie_status(None, today) == "unknown"


def test_prospective_live_check_uses_only_earlier_scores_and_never_rewrites() -> None:
    sql = live_check_insert_sql("prospective", "run-1", "2026-12-15T10:00:00+00:00")
    assert "r.finished_at < d.first_downloaded_at" in sql
    assert "where not exists" in sql and "p.check_kind = 'prospective'" in sql
    assert "'prospective'" in sql and "'run-1'" in sql


def test_retrospective_live_check_uses_the_latest_run_and_a_year_before_the_exclusion() -> None:
    sql = live_check_insert_sql("retrospective", "run-1", "2026-12-15T10:00:00+00:00")
    assert "order by finished_at desc limit 1" in sql
    assert "ry.data_year < year(n.excl_date)" in sql
    assert "not exists" not in sql
    with pytest.raises(ValueError):
        live_check_insert_sql("sideways", "r", "t")


def test_dbt_result_rows() -> None:
    doc = {
        "metadata": {"invocation_id": "inv-1", "generated_at": "2026-12-15T10:00:00Z"},
        "results": [
            {
                "unique_id": "test.mpr.unique_provider_risk_npi.abc123",
                "status": "fail",
                "failures": 2,
                "execution_time": 0.123,
                "message": "Got 2 results",
                "adapter_response": {},
            },
            {
                "unique_id": "model.mpr.provider_risk",
                "status": "success",
                "failures": None,
                "execution_time": 4.5,
                "message": "SUCCESS 1",
                "adapter_response": {"rows_affected": 1296739},
            },
        ],
    }
    rows = dbt_result_rows("run-1", doc)
    assert rows[0]["resource_type"] == "test" and rows[0]["failures"] == 2
    assert rows[0]["name"] == "abc123" and rows[0]["invocation_id"] == "inv-1"
    assert rows[1]["name"] == "provider_risk" and rows[1]["rows_affected"] == 1296739


def _t(seconds: float) -> datetime:
    return datetime(2026, 12, 15, 10, tzinfo=UTC) + timedelta(seconds=seconds)


def test_warehouse_seconds_merges_queries_within_auto_suspend() -> None:
    # two queries 30 s apart share one resume: 0-10 and 40-50 -> 50 s + 60 s tail
    assert warehouse_seconds([(_t(0), _t(10)), (_t(40), _t(50))]) == 110
    # 200 s apart: two resumes, each at least 60 s plus the tail
    assert warehouse_seconds([(_t(0), _t(1)), (_t(200), _t(201))]) == 61 + 61
    # overlapping queries count once
    assert warehouse_seconds([(_t(0), _t(100)), (_t(10), _t(20))]) == 160
    assert warehouse_seconds([]) == 0


def test_materialize_private_key_writes_a_private_file_and_drops_the_variable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.setenv(KEY_ENV, "-----BEGIN PRIVATE KEY-----\nabc\n-----END PRIVATE KEY-----")
    monkeypatch.setenv("SNOWFLAKE_PIPELINE_PRIVATE_KEY_PATH", "unused")
    monkeypatch.setenv("DBT_SNOWFLAKE_PRIVATE_KEY_PATH", "unused")
    try:
        path = materialize_private_key()
        assert path is not None and path.read_text().startswith("-----BEGIN PRIVATE KEY-----")
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert KEY_ENV not in os.environ
        assert os.environ["SNOWFLAKE_PIPELINE_PRIVATE_KEY_PATH"] == str(path)
        assert os.environ["DBT_SNOWFLAKE_PRIVATE_KEY_PATH"] == str(path)
        assert materialize_private_key() is None  # nothing left to do the second time
    finally:
        get_settings.cache_clear()


def test_metered_hours_are_split_across_the_runs_in_them() -> None:
    h = datetime(2026, 12, 15, 21, tzinfo=UTC)
    m = timedelta(minutes=1)
    runs = [
        ("long", h + 0 * m, h + 30 * m),  # 30 min in hour 21
        ("short", h + 40 * m, h + 50 * m),  # 10 min in hour 21
        ("spans", h + 50 * m, h + 70 * m),  # 10 min in hour 21, 10 min in hour 22
    ]
    out = allocate_hours(runs, {h: 1.0, h + 60 * m: 0.5, h - 60 * m: 9.0})
    assert out["long"] == pytest.approx(0.6)
    assert out["short"] == pytest.approx(0.2)
    assert out["spans"] == pytest.approx(0.2 + 0.5)
    # the hour with no run (9.0) is not assigned; the rest adds up
    assert sum(out.values()) == pytest.approx(1.5)
