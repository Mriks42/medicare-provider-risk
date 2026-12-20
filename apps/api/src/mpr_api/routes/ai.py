"""AI features (M7): "Ask the data" and provider briefs, both run as background jobs.

The API never holds the LLM key. A feature is offered while a worker that runs its job kind has
a fresh heartbeat in app.workers (the worker registers `ask` and `brief` only when it has the
key, the Snowflake agent user and the guidance index). Each investigator may start
AI_DAILY_JOBS_PER_USER AI jobs per 24 hours (cost guard).
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from mpr_api.auth import CurrentUser
from mpr_api.deps import fetch_one, get_session
from mpr_api.routes.jobs import job_view
from mpr_common.jobs import enqueue
from mpr_common.models import Job
from mpr_common.settings import get_settings

router = APIRouter(tags=["ai"])
AI_KINDS = ("ask", "brief")
HEARTBEAT_MAX_AGE_SECONDS = 90


def live_ai_kinds() -> list[str]:
    """AI job kinds that a live worker runs right now."""
    try:
        row = fetch_one(
            "select coalesce(array_agg(distinct k), '{}') as kinds "
            "from app.workers, unnest(kinds) as k "
            f"where heartbeat_at > now() - interval '{HEARTBEAT_MAX_AGE_SECONDS} seconds'"
        )
    except Exception:  # before the migration, or no app schema: no AI
        return []
    kinds = list((row or {}).get("kinds") or [])
    return [k for k in AI_KINDS if k in kinds]


def _require(kind: str, session: Session, user: Any) -> None:
    if kind not in live_ai_kinds():
        raise HTTPException(status_code=503, detail="This AI feature is not available right now")
    limit = get_settings().ai_daily_jobs_per_user
    used = session.scalar(
        select(func.count())
        .select_from(Job)
        .where(
            Job.created_by == user.id,
            Job.kind.in_(AI_KINDS),
            Job.created_at > func.now() - text("interval '24 hours'"),
        )
    )
    if (used or 0) >= limit:
        raise HTTPException(
            status_code=429, detail=f"Daily limit of {limit} AI requests reached; try tomorrow"
        )


class AskRequest(BaseModel):
    question: str = Field(min_length=3, max_length=500)


@router.post("/api/ai/ask", status_code=202)
def ask(
    request: AskRequest, user: CurrentUser, session: Annotated[Session, Depends(get_session)]
) -> dict[str, Any]:
    _require("ask", session, user)
    question = " ".join(request.question.split())
    job = enqueue(session, "ask", {"question": question}, user_id=user.id, max_attempts=2)
    return job_view(job)


@router.post("/api/providers/{npi}/brief", status_code=202)
def create_brief(
    npi: str, user: CurrentUser, session: Annotated[Session, Depends(get_session)]
) -> dict[str, Any]:
    if not (npi.isdigit() and len(npi) == 10):
        raise HTTPException(status_code=422, detail="An NPI has 10 digits")
    if (
        fetch_one("select 1 as ok from serving.provider_risk where npi = :npi", {"npi": npi})
        is None
    ):
        raise HTTPException(status_code=404, detail="No score for this NPI in the latest run")
    _require("brief", session, user)
    job = enqueue(session, "brief", {"npi": npi}, user_id=user.id, max_attempts=2)
    return job_view(job)


@router.get("/api/providers/{npi}/brief")
def latest_brief(
    npi: str, user: CurrentUser, session: Annotated[Session, Depends(get_session)]
) -> dict[str, Any]:
    """The newest brief job for this provider that the investigator started."""
    job = session.scalars(
        select(Job)
        .where(Job.kind == "brief", Job.created_by == user.id, Job.payload["npi"].astext == npi)
        .order_by(Job.created_at.desc())
        .limit(1)
    ).first()
    if job is None:
        raise HTTPException(status_code=404, detail="No brief yet")
    return job_view(job)
