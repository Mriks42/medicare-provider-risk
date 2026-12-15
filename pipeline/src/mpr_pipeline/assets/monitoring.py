"""Monitoring assets: data freshness per source, and the live check (logic in ../monitoring.py).

source_freshness  appends one row per source per run to MPR.OPS.SOURCE_FRESHNESS: latest
                  release, coverage, age and a status. It also asks the CMS catalog whether a
                  newer billing year exists, and flags when a newer label year makes retraining due.
live_check        for providers newly excluded in each monthly LEIE file, where the model ranked
                  them (MPR.OPS.LIVE_CHECK_PROVIDERS; the dbt view SERVING.LIVE_CHECK sums it up).
"""

import json
from datetime import UTC, datetime
from typing import Any

import dagster as dg
from dagster_dbt import get_asset_key_for_model
from dagster_snowflake import SnowflakeResource

from mpr_common import http
from mpr_common.settings import get_settings
from mpr_pipeline.assets.dbt import mpr_dbt_assets
from mpr_pipeline.assets.loading import markdown_table
from mpr_pipeline.monitoring import (
    LEIE_STALE_DAYS,
    LIVE_CHECK_SUMMARY_SQL,
    age_days,
    as_date,
    expected_supplement_month,
    leie_status,
    live_check_insert_sql,
)
from mpr_pipeline.ops_tables import (
    FRESHNESS_COLUMNS,
    FRESHNESS_TABLE,
    LIVE_CHECK_COLUMNS,
    LIVE_CHECK_TABLE,
    SCORE_RUNS_TABLE,
    create_table_sql,
)
from mpr_pipeline.snowflake_load import sql_literal
from mpr_pipeline.snowflake_write import write_rows
from mpr_pipeline.sources.cms import fetch_catalog, parse_catalog


def _key(model: str) -> dg.AssetKey:
    return get_asset_key_for_model([mpr_dbt_assets], model)


@dg.asset(
    group_name="monitoring",
    kinds={"python", "snowflake"},
    deps=[
        "leie_snapshots_raw_table",
        "leie_supplements_raw_table",
        "cms_by_provider_raw_table",
        "npi_matching",
        _key("provider_year_labels"),
        "score_runs",
        "scoring_models",
    ],
    description=(
        "Freshness per source (LEIE, supplements, CMS years incl. a live catalog check, NPI "
        "Registry cache, labels, scores), appended to OPS.SOURCE_FRESHNESS."
    ),
)
def source_freshness(
    context: dg.AssetExecutionContext, snowflake: SnowflakeResource
) -> dg.MaterializeResult:
    settings = get_settings()
    now = datetime.now(UTC)
    today = now.date()
    rows: list[dict[str, Any]] = []
    with snowflake.get_connection() as conn:
        cur = conn.cursor()
        tag = f"mpr:{context.run_id}:source_freshness"
        cur.execute(f"ALTER SESSION SET QUERY_TAG = {sql_literal(tag)}")

        def one(sql: str, width: int) -> tuple[Any, ...]:
            cur.execute(sql)
            return tuple(cur.fetchone() or (None,) * width)

        # LEIE full database
        release, label, covers, downloaded, loaded = one(
            "select release, details:label::varchar, details:covers_through::varchar, "
            "downloaded_at, loaded_at from MPR.OPS.INGEST_MANIFEST where source = 'leie' "
            "order by release desc limit 1",
            5,
        )
        rows.append(
            {
                "source": "leie",
                "description": "OIG LEIE full database (UPDATED.csv), monthly",
                "latest_release": release,
                "coverage": f"file {label}, exclusions through {covers}",
                "age_days": age_days(release, today),
                "status": leie_status(release, today),
                "detail": f"stale after {LEIE_STALE_DAYS} days without a new monthly file",
                "last_downloaded_at": downloaded,
                "last_loaded_at": loaded,
            }
        )

        # LEIE monthly supplements
        month, sup_release, sup_dl, sup_loaded, files = one(
            "select max(split_part(split_part(item, '/', 1), '=', 2)), max(release), "
            "max(downloaded_at), max(loaded_at), count(*) from MPR.OPS.INGEST_MANIFEST "
            "where source = 'leie_supplements'",
            5,
        )
        expected = expected_supplement_month(today)
        rows.append(
            {
                "source": "leie_supplements",
                "description": "OIG LEIE monthly supplements (new exclusions, reinstatements)",
                "latest_release": sup_release,
                "coverage": f"months through {month} ({files} files archived)",
                "age_days": age_days(sup_release, today),
                "status": "ok" if month and month >= expected else "stale",
                "detail": f"the {expected} supplement is due by now",
                "last_downloaded_at": sup_dl,
                "last_loaded_at": sup_loaded,
            }
        )

        # CMS billing years: what's loaded vs what the catalog offers today
        cms_release, cms_dl, cms_loaded = one(
            "select max(release), max(downloaded_at), max(loaded_at) "
            "from MPR.OPS.INGEST_MANIFEST where source = 'cms_by_provider'",
            3,
        )
        first_year, last_year, n_years = one(
            "select min(data_year), max(data_year), count(distinct data_year) "
            "from MPR.CLEAN.PROVIDER_YEAR",
            3,
        )
        try:
            with http.make_client(settings) as client:
                catalog_years = sorted({r.year for r in parse_catalog(fetch_catalog(client))})
            newest = catalog_years[-1] if catalog_years else None
            cms_status = "ok" if newest is not None and newest <= (last_year or 0) else "attention"
            cms_detail = f"CMS catalog today: {catalog_years[0]}-{newest}"
            if cms_status != "ok":
                cms_detail += f"; year {newest} is published but not loaded"
        except Exception as e:  # a catalog hiccup must not fail monitoring
            cms_status, cms_detail = "unknown", f"catalog check failed: {type(e).__name__}"
        rows.append(
            {
                "source": "cms_by_provider",
                "description": "CMS Medicare Physician & Other Practitioners, by Provider (yearly)",
                "latest_release": cms_release,
                "coverage": f"data years {first_year}-{last_year} ({n_years} years)",
                "age_days": age_days(cms_release, today),
                "status": cms_status,
                "detail": cms_detail,
                "last_downloaded_at": cms_dl,
                "last_loaded_at": cms_loaded,
            }
        )

        # NPI Registry answers cache
        cache_rows, last_fetch = one(
            "select count(*), max(fetched_at) from MPR.RAW.NPI_REGISTRY_CACHE", 2
        )
        rows.append(
            {
                "source": "npi_registry",
                "description": "NPI Registry API answers (cached; used for LEIE entries without an NPI)",
                "latest_release": str(as_date(last_fetch)) if last_fetch else None,
                "coverage": f"{int(cache_rows or 0):,} cached answers",
                "age_days": age_days(last_fetch, today),
                "status": "ok",
                "detail": "queried only for new exclusions; the age is informational",
                "last_downloaded_at": last_fetch,
                "last_loaded_at": last_fetch,
            }
        )

        # Labels and the model: is a newer year labelable than the champion's test year?
        (labelable,) = one(
            "select max(data_year) from MPR.FEATURES.PROVIDER_YEAR_LABELS where window_complete",
            1,
        )
        model_version, test_year = one(
            "select model_version, test_year from MPR.ML.MODELS where alias = 'champion' "
            "order by recorded_at desc limit 1",
            2,
        )
        retrain = labelable is not None and test_year is not None and labelable > test_year
        rows.append(
            {
                "source": "labels",
                "description": "2-year LEIE label windows (complete when LEIE covers them + 1 month)",
                "latest_release": str(labelable) if labelable else None,
                "coverage": f"latest labelable data year {labelable}",
                "age_days": None,
                "status": "attention" if retrain else "ok",
                "detail": (
                    f"retraining due: {labelable} is labelable, the champion (version "
                    f"{model_version}) was tested on {test_year}"
                    if retrain
                    else f"champion version {model_version} tested on {test_year}; nothing newer to learn from"
                ),
                "last_downloaded_at": None,
                "last_loaded_at": None,
            }
        )

        run_version, run_years, run_finished, run_rows = one(
            f"select model_version, years, finished_at, rows_scored from {SCORE_RUNS_TABLE} "
            "where status = 'complete' order by finished_at desc limit 1",
            4,
        )
        if run_finished:
            rows.append(
                {
                    "source": "scores",
                    "description": "Risk scores (ML.SCORES) from the champion model",
                    "latest_release": str(as_date(run_finished)),
                    "coverage": (
                        f"data years {', '.join(map(str, json.loads(run_years)))}, "
                        f"{int(run_rows):,} provider-years, model version {run_version}"
                    ),
                    "age_days": age_days(run_finished, today),
                    "status": "ok",
                    "detail": "re-scored only when the model or the features change",
                    "last_downloaded_at": None,
                    "last_loaded_at": run_finished,
                }
            )

        checked_at = now.isoformat(timespec="seconds")
        for r in rows:
            r["run_key"] = context.run_id
            r["checked_at"] = checked_at
        write_rows(cur, FRESHNESS_TABLE, FRESHNESS_COLUMNS, rows)

    table = [{k: r[k] for k in ("source", "latest_release", "status", "coverage")} for r in rows]
    not_ok = [r["source"] for r in rows if r["status"] != "ok"]
    if not_ok:
        context.log.warning(f"sources needing attention: {not_ok}")
    return dg.MaterializeResult(
        metadata={
            "sources": dg.MetadataValue.md(markdown_table(table)),
            "needs_attention": ", ".join(not_ok) or "none",
        }
    )


@dg.asset(
    group_name="monitoring",
    kinds={"snowflake"},
    deps=["provider_scores", "score_runs", _key("leie_exclusions"), _key("stg_leie__supplements")],
    description=(
        "Live check: for providers newly excluded in each monthly LEIE file, the percentile "
        "the model ranked them at (OPS.LIVE_CHECK_PROVIDERS; prospective and retrospective)."
    ),
)
def live_check(
    context: dg.AssetExecutionContext, snowflake: SnowflakeResource
) -> dg.MaterializeResult:
    checked_at = datetime.now(UTC).isoformat(timespec="seconds")
    with snowflake.get_connection() as conn:
        cur = conn.cursor()
        cur.execute(
            f"ALTER SESSION SET QUERY_TAG = {sql_literal(f'mpr:{context.run_id}:live_check')}"
        )
        cur.execute(create_table_sql(LIVE_CHECK_TABLE, LIVE_CHECK_COLUMNS))
        cur.execute("begin")
        cur.execute(f"delete from {LIVE_CHECK_TABLE} where check_kind = 'retrospective'")
        cur.execute(live_check_insert_sql("retrospective", context.run_id, checked_at))
        retro = cur.rowcount
        cur.execute(live_check_insert_sql("prospective", context.run_id, checked_at))
        pro = cur.rowcount
        cur.execute("commit")
        cur.execute(LIVE_CHECK_SUMMARY_SQL)
        summary = [
            {
                "kind": r[0],
                "months": r[1],
                "fraud_exclusions": r[2],
                "in_scored_year": r[3],
                "median_percentile": round(float(r[4]), 1) if r[4] is not None else None,
                "top_1pct": r[5],
                "top_5pct": r[6],
            }
            for r in cur.fetchall()
        ]
    context.log.info(
        f"live check: {retro} retrospective rows, {pro} new prospective rows; {summary}"
    )
    return dg.MaterializeResult(
        metadata={
            "retrospective_rows": retro,
            "new_prospective_rows": pro,
            "summary": dg.MetadataValue.md(markdown_table(summary)),
        }
    )
