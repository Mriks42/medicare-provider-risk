"""Snowflake tables the M5 Python code writes (ML and OPS schemas): names and column types.

They're created with CREATE TABLE IF NOT EXISTS by whoever writes first, and read by the dbt
serving models through the `ml` and `ops` sources in dbt/models/sources.yml.
"""

from __future__ import annotations

from typing import Any

FEATURES_TABLE = "MPR.FEATURES.PROVIDER_YEAR_FEATURES"

SCORES_TABLE = "MPR.ML.SCORES"
SCORES_COLUMNS: dict[str, str] = {
    "score_run_id": "VARCHAR",
    "npi": "VARCHAR",
    "data_year": "NUMBER(4,0)",
    "score": "FLOAT",
    "rank": "NUMBER(10,0)",
    "n_scored": "NUMBER(10,0)",
    "percentile": "FLOAT",
    "tier": "VARCHAR",
    "top_reason": "VARCHAR",
    "reasons": "VARIANT",
    "model_name": "VARCHAR",
    "model_version": "VARCHAR",
    "scored_at": "TIMESTAMP_TZ",
}

SCORE_RUNS_TABLE = "MPR.ML.SCORE_RUNS"
SCORE_RUNS_COLUMNS: dict[str, str] = {
    "score_run_id": "VARCHAR",
    "run_key": "VARCHAR",
    "model_name": "VARCHAR",
    "model_version": "VARCHAR",
    "model_run_id": "VARCHAR",
    "years": "VARCHAR",
    "rows_scored": "NUMBER",
    "fingerprint": "VARCHAR",
    "scoring_version": "VARCHAR",
    "status": "VARCHAR",
    "started_at": "TIMESTAMP_TZ",
    "finished_at": "TIMESTAMP_TZ",
    "seconds": "FLOAT",
    "details": "VARIANT",
}

MODELS_TABLE = "MPR.ML.MODELS"
MODELS_COLUMNS: dict[str, str] = {
    "model_name": "VARCHAR",
    "model_version": "VARCHAR",
    "alias": "VARCHAR",
    "model_run_id": "VARCHAR",
    "train_years": "VARCHAR",
    "valid_year": "NUMBER(4,0)",
    "test_year": "NUMBER(4,0)",
    "label_window": "NUMBER(2,0)",
    "n_features": "NUMBER",
    "report": "VARIANT",
    "recorded_at": "TIMESTAMP_TZ",
}

DRIFT_TABLE = "MPR.OPS.FEATURE_DRIFT"
DRIFT_COLUMNS: dict[str, str] = {
    "score_run_id": "VARCHAR",
    "run_key": "VARCHAR",
    "ref_year": "NUMBER(4,0)",
    "cur_year": "NUMBER(4,0)",
    "feature": "VARCHAR",
    "label": "VARCHAR",
    "psi": "FLOAT",
    "level": "VARCHAR",
    "ref_mean": "FLOAT",
    "cur_mean": "FLOAT",
    "ref_median": "FLOAT",
    "cur_median": "FLOAT",
    "ref_missing_share": "FLOAT",
    "cur_missing_share": "FLOAT",
    "computed_at": "TIMESTAMP_TZ",
}

FRESHNESS_TABLE = "MPR.OPS.SOURCE_FRESHNESS"
FRESHNESS_COLUMNS: dict[str, str] = {
    "run_key": "VARCHAR",
    "source": "VARCHAR",
    "description": "VARCHAR",
    "latest_release": "VARCHAR",
    "coverage": "VARCHAR",
    "age_days": "NUMBER",
    "status": "VARCHAR",
    "detail": "VARCHAR",
    "last_downloaded_at": "TIMESTAMP_TZ",
    "last_loaded_at": "TIMESTAMP_TZ",
    "checked_at": "TIMESTAMP_TZ",
}

LIVE_CHECK_TABLE = "MPR.OPS.LIVE_CHECK_PROVIDERS"
LIVE_CHECK_COLUMNS: dict[str, str] = {
    "check_kind": "VARCHAR",
    "leie_month": "VARCHAR",
    "published_on": "DATE",
    "first_downloaded_at": "TIMESTAMP_TZ",
    "exclusion_id": "VARCHAR",
    "npi": "VARCHAR",
    "excl_date": "DATE",
    "excl_type": "VARCHAR",
    "fraud_related": "BOOLEAN",
    "score_run_id": "VARCHAR",
    "model_version": "VARCHAR",
    "scores_finished_at": "TIMESTAMP_TZ",
    "data_year": "NUMBER(4,0)",
    "in_scored_population": "BOOLEAN",
    "score": "FLOAT",
    "rank": "NUMBER(10,0)",
    "n_scored": "NUMBER(10,0)",
    "percentile": "FLOAT",
    "tier": "VARCHAR",
    "run_key": "VARCHAR",
    "checked_at": "TIMESTAMP_TZ",
}

DBT_RESULTS_TABLE = "MPR.OPS.DBT_RESULTS"
DBT_RESULTS_COLUMNS: dict[str, str] = {
    "run_key": "VARCHAR",
    "invocation_id": "VARCHAR",
    "unique_id": "VARCHAR",
    "resource_type": "VARCHAR",
    "name": "VARCHAR",
    "status": "VARCHAR",
    "failures": "NUMBER",
    "rows_affected": "NUMBER",
    "execution_seconds": "FLOAT",
    "message": "VARCHAR",
    "completed_at": "TIMESTAMP_TZ",
}

RUNS_TABLE = "MPR.OPS.PIPELINE_RUNS"
RUNS_COLUMNS: dict[str, str] = {
    "run_key": "VARCHAR",
    "job": "VARCHAR",
    "env": "VARCHAR",
    "status": "VARCHAR",
    "started_at": "TIMESTAMP_TZ",
    "finished_at": "TIMESTAMP_TZ",
    "seconds": "FLOAT",
    "image_tag": "VARCHAR",
    "git_sha": "VARCHAR",
    "credits_estimated": "FLOAT",
    "credits_metered": "FLOAT",
    "failed_steps": "VARCHAR",
    "error": "VARCHAR",
    # An operator's explanation of a failed or lost run (what went wrong, how it was fixed),
    # added with `python -m mpr_pipeline.run --annotate RUN_KEY "note"`. The raw error stays.
    "note": "VARCHAR",
}


ALL_TABLES: dict[str, dict[str, str]] = {
    SCORES_TABLE: SCORES_COLUMNS,
    SCORE_RUNS_TABLE: SCORE_RUNS_COLUMNS,
    MODELS_TABLE: MODELS_COLUMNS,
    DRIFT_TABLE: DRIFT_COLUMNS,
    FRESHNESS_TABLE: FRESHNESS_COLUMNS,
    LIVE_CHECK_TABLE: LIVE_CHECK_COLUMNS,
    DBT_RESULTS_TABLE: DBT_RESULTS_COLUMNS,
    RUNS_TABLE: RUNS_COLUMNS,
}


def create_table_sql(table: str, columns: dict[str, str]) -> str:
    defs = ", ".join(f"{c.upper()} {t}" for c, t in columns.items())
    return f"CREATE TABLE IF NOT EXISTS {table} ({defs})"


def ensure_all(cur: Any) -> None:
    """Create every table above if it's missing (metadata only, no warehouse time).

    The dbt serving views read them, and Snowflake can't create a view over a missing table,
    so a brand-new database needs them before the first dbt build.
    """
    for table, columns in ALL_TABLES.items():
        cur.execute(create_table_sql(table, columns))
