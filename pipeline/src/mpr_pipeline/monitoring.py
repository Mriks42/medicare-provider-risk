"""Monitoring logic without Dagster: freshness rules, the live-check SQL, dbt result rows.

The assets in assets/monitoring.py and assets/dbt.py run these against Snowflake.

Live check (OPS.LIVE_CHECK_PROVIDERS): for providers newly excluded in each monthly LEIE file,
where did the model rank them? Two kinds:
  prospective    scores from the latest scoring run that finished BEFORE the pipeline
                 downloaded that month's LEIE file. This is the real test: the ranking existed
                 before the news. Written once and never changed, so the history accumulates.
  retrospective  the current scores, recomputed every run. It backfills the months before
                 scoring existed (supplements go back to 2025-01), using the latest scored
                 billing year before the exclusion date.
Only NPIs that LEIE gives itself are matched, as for the labels.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta
from typing import Any

from mpr_pipeline.ops_tables import (
    LIVE_CHECK_COLUMNS,
    LIVE_CHECK_TABLE,
    SCORE_RUNS_TABLE,
    SCORES_TABLE,
)
from mpr_pipeline.snowflake_load import sql_literal

LEIE_STALE_DAYS = 45
LIVE_CHECK_KINDS = ("retrospective", "prospective")


def as_date(value: Any) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def age_days(value: Any, today: date) -> int | None:
    d = as_date(value)
    return (today - d).days if d else None


def expected_supplement_month(today: date) -> str:
    """OIG posts month m's supplement around the 10th of month m+1 (we allow 10 days)."""
    shifted = today - timedelta(days=10)
    previous_month_end = shifted.replace(day=1) - timedelta(days=1)
    return previous_month_end.strftime("%Y-%m")


def leie_status(release: Any, today: date) -> str:
    age = age_days(release, today)
    return "unknown" if age is None else "ok" if age <= LEIE_STALE_DAYS else "stale"


NEW_EXCLUSIONS_CTE = f"""
sup as (
    select exclusion_id, supplement_month as leie_month, try_to_date(release) as published_on
    from MPR.CLEAN.STG_LEIE__SUPPLEMENTS
    where kind = 'excl'
    qualify row_number() over (partition by exclusion_id order by supplement_month, release) = 1
),
downloads as (
    select split_part(split_part(item, '/', 1), '=', 2) as leie_month,
           min(downloaded_at) as first_downloaded_at
    from MPR.OPS.INGEST_MANIFEST
    where source = 'leie_supplements' and item like '%/excl'
    group by 1
),
new_excl as (
    select s.leie_month, s.published_on, d.first_downloaded_at, e.exclusion_id, e.npi,
           e.excl_date, e.excl_type, e.fraud_related
    from sup s
    join MPR.CLEAN.LEIE_EXCLUSIONS e on e.exclusion_id = s.exclusion_id
    left join downloads d on d.leie_month = s.leie_month
),
run_years as (
    select r.score_run_id, y.value::int as data_year
    from {SCORE_RUNS_TABLE} r, lateral flatten(input => parse_json(r.years)) y
    where r.status = 'complete'
)"""

_RUNS_FOR_MONTH = {
    # the current scores for every month
    "retrospective": f"""
runs_for_month as (
    select n.leie_month, r.score_run_id, r.model_version, r.finished_at
    from (select distinct leie_month from new_excl) n
    cross join (
        select score_run_id, model_version, finished_at from {SCORE_RUNS_TABLE}
        where status = 'complete' order by finished_at desc limit 1
    ) r
)""",
    # per month: the latest run that finished before we first downloaded that month's file
    "prospective": f"""
runs_for_month as (
    select d.leie_month, r.score_run_id, r.model_version, r.finished_at
    from (select distinct leie_month, first_downloaded_at from new_excl) d
    join {SCORE_RUNS_TABLE} r
      on r.status = 'complete' and r.finished_at < d.first_downloaded_at
    qualify row_number() over (partition by d.leie_month order by r.finished_at desc) = 1
)""",
}

_GUARD = {
    "retrospective": "",
    # prospective rows are written once: never re-judge a month with later scores
    "prospective": f"""
where not exists (
    select 1 from {LIVE_CHECK_TABLE} p
    where p.check_kind = 'prospective' and p.leie_month = x.leie_month
      and p.exclusion_id = x.exclusion_id
)""",
}


def live_check_insert_sql(kind: str, run_key: str, checked_at: str) -> str:
    """INSERT ... SELECT of the live-check rows of one kind."""
    if kind not in LIVE_CHECK_KINDS:
        raise ValueError(f"unknown live check kind {kind!r}")
    columns = ", ".join(c.upper() for c in LIVE_CHECK_COLUMNS)
    return f"""
insert into {LIVE_CHECK_TABLE} ({columns})
with {NEW_EXCLUSIONS_CTE.strip()},
{_RUNS_FOR_MONTH[kind].strip()},
picked as (
    select n.*, rm.score_run_id, rm.model_version, rm.finished_at as scores_finished_at,
           max(case when ry.data_year < year(n.excl_date) then ry.data_year end) as data_year
    from new_excl n
    join runs_for_month rm on rm.leie_month = n.leie_month
    left join run_years ry on ry.score_run_id = rm.score_run_id
    group by all
),
x as (
    select p.*, s.score, s.rank, s.n_scored, s.percentile, s.tier
    from picked p
    left join {SCORES_TABLE} s
      on s.score_run_id = p.score_run_id and s.data_year = p.data_year and s.npi = p.npi
)
select {sql_literal(kind)}, x.leie_month, x.published_on, x.first_downloaded_at, x.exclusion_id,
       x.npi, x.excl_date, x.excl_type, x.fraud_related, x.score_run_id, x.model_version,
       x.scores_finished_at, x.data_year, x.score is not null, x.score, x.rank, x.n_scored,
       x.percentile, x.tier, {sql_literal(run_key)}, {sql_literal(checked_at)}::timestamp_tz
from x
{_GUARD[kind].strip()}
"""


LIVE_CHECK_SUMMARY_SQL = f"""
select check_kind, count(distinct leie_month),
       count_if(fraud_related), count_if(fraud_related and in_scored_population),
       median(case when fraud_related and in_scored_population then percentile end),
       count_if(fraud_related and tier = 'high'),
       count_if(fraud_related and rank <= 0.05 * n_scored)
from {LIVE_CHECK_TABLE}
group by 1 order by 1
"""


def dbt_result_rows(run_key: str, run_results: Mapping[str, Any]) -> list[dict[str, Any]]:
    """One row per dbt node from a run_results.json document (for OPS.DBT_RESULTS)."""
    meta = run_results.get("metadata", {})
    completed = meta.get("generated_at") or datetime.now(UTC).isoformat()
    rows = []
    for r in run_results.get("results", []):
        unique_id = str(r.get("unique_id", ""))
        parts = unique_id.split(".")
        response = r.get("adapter_response") or {}
        message = r.get("message")
        rows.append(
            {
                "run_key": run_key,
                "invocation_id": meta.get("invocation_id"),
                "unique_id": unique_id,
                "resource_type": parts[0] if parts else None,
                "name": parts[-1] if parts else None,
                "status": r.get("status"),
                "failures": r.get("failures"),
                "rows_affected": response.get("rows_affected"),
                "execution_seconds": round(float(r.get("execution_time") or 0.0), 2),
                "message": str(message)[:1000] if message is not None else None,
                "completed_at": completed,
            }
        )
    return rows
