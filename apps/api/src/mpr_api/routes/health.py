"""Data health page: freshness per source, pipeline runs with credits, dbt test results, the live
check history and feature drift. Plus /healthz for load balancers and Docker."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from mpr_api.auth import CurrentUser
from mpr_api.deps import fetch_all, fetch_one

router = APIRouter(tags=["health"])


@router.get("/healthz")
def healthz() -> dict[str, str]:
    """Liveness + database reachability. No auth, no data."""
    try:
        fetch_one("select 1 as ok")
    except Exception as e:
        raise HTTPException(
            status_code=503, detail=f"database unavailable: {type(e).__name__}"
        ) from e
    return {"status": "ok"}


@router.get("/api/health")
def data_health(user: CurrentUser) -> dict[str, Any]:
    sources = fetch_all("select * from serving.data_freshness order by source")
    runs = fetch_all("select * from serving.pipeline_runs order by started_at desc limit 20")
    dbt_summary = fetch_all(
        "select resource_type, status, count(*) as n from serving.dbt_results group by 1, 2 "
        "order by 1, 2"
    )
    dbt_problems = fetch_all(
        "select name, resource_type, status, failures, message from serving.dbt_results "
        "where status in ('error', 'fail', 'warn') order by status, name"
    )
    dbt_run = fetch_one(
        "select run_key, max(completed_at) as completed_at, count(distinct invocation_id) as invocations "
        "from serving.dbt_results group by run_key"
    )
    live_check = fetch_all("select * from serving.live_check order by leie_month, check_kind")
    drift = fetch_all(
        "select feature, label, psi, level, ref_year, cur_year from serving.feature_drift "
        "order by psi desc nulls last limit 15"
    )
    export = fetch_one(
        "select export_id, max(loaded_at) as loaded_at, count(*) as tables, sum(rows) as rows "
        "from serving.export_log group by export_id order by max(loaded_at) desc limit 1"
    )
    return {
        "sources": sources,
        "runs": runs,
        "dbt": {"run": dbt_run, "summary": dbt_summary, "problems": dbt_problems},
        "live_check": live_check,
        "drift": drift,
        "export": export,
    }
