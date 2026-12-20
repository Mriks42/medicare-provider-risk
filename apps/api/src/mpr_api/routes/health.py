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
        "ai": ai_usage(),
    }


def ai_usage(days: int = 30) -> dict[str, Any] | None:
    """AI use over the last `days` days (all investigators): jobs, LLM cost and tokens, Snowflake
    credits of "Ask the data" (estimated from query time), sentences the checkers removed, and
    the workers that run AI jobs. None before the M7 migration."""
    window = f"now() - interval '{int(days)} days'"
    try:
        jobs = fetch_all(
            f"select kind, status, count(*) as n, avg(duration_ms)::int as avg_ms from app.jobs "
            f"where kind in ('ask', 'brief') and created_at > {window} group by 1, 2 order by 1, 2"
        )
        llm = fetch_all(
            "select purpose, model, count(*) as calls, sum(input_tokens + cache_read_tokens "
            "+ cache_write_tokens) as input_tokens, sum(output_tokens) as output_tokens, "
            "sum(cost_usd)::float as cost_usd, avg(latency_ms)::int as avg_latency_ms "
            f"from app.llm_calls where created_at > {window} group by 1, 2 order by 1"
        )
        ask = fetch_one(
            "select count(*) as queries, count(distinct job_id) as questions, "
            "sum(credits_est)::float as credits_est, "
            "sum(case when status = 'ok' then 1 else 0 end) as ok, "
            "sum(case when status in ('error', 'rejected') then 1 else 0 end) as failed "
            f"from app.ask_queries where created_at > {window}"
        )
        removals = fetch_all(
            "select kind, reason, count(*) as n from app.ai_removals "
            f"where created_at > {window} group by 1, 2 order by 1, 3 desc"
        )
        workers = fetch_all(
            "select name, kinds, heartbeat_at, info -> 'off' as off from app.workers "
            "where heartbeat_at > now() - interval '90 seconds' order by name"
        )
    except Exception:
        return None
    return {
        "days": days,
        "jobs": jobs,
        "llm": llm,
        "ask": ask,
        "removals": removals,
        "workers": workers,
        "cost_usd": round(sum(r["cost_usd"] or 0 for r in llm), 6),
    }
