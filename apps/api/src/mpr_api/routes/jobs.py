"""Background jobs: CSV exports of the risk list (M6), "Ask the data" and briefs (M7, routes/ai.py)."""

from __future__ import annotations

import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from mpr_api.auth import CurrentUser
from mpr_api.deps import get_session
from mpr_common.jobs import enqueue
from mpr_common.models import Job
from mpr_common.settings import get_settings
from mpr_common.storage import build_storage

router = APIRouter(prefix="/api/jobs", tags=["jobs"])


class ExportRequest(BaseModel):
    state: str | None = None
    specialty: str | None = None
    tier: Literal["high", "elevated", "low"] | None = None
    q: str | None = Field(default=None, max_length=100)
    excluded: bool | None = None
    limit: int = Field(default=1000, ge=1)


def job_view(job: Job) -> dict[str, Any]:
    return {
        "id": str(job.id),
        "kind": job.kind,
        "status": job.status,
        "payload": job.payload,
        "result": job.result,
        "error": job.error,
        "attempts": job.attempts,
        "max_attempts": job.max_attempts,
        "created_at": job.created_at,
        "started_at": job.started_at,
        "finished_at": job.finished_at,
        "duration_ms": job.duration_ms,
        "cost_usd": float(job.cost_usd or 0),
        "input_tokens": job.input_tokens,
        "output_tokens": job.output_tokens,
    }


@router.post("/exports", status_code=202)
def create_export(
    request: ExportRequest, user: CurrentUser, session: Annotated[Session, Depends(get_session)]
) -> dict[str, Any]:
    payload = request.model_dump()
    payload["limit"] = min(request.limit, get_settings().export_max_rows)
    job = enqueue(session, "provider_export", payload, user_id=user.id)
    return job_view(job)


def _own_job(session: Session, job_id: uuid.UUID, user: Any) -> Job:
    job = session.get(Job, job_id)
    if job is None or (job.created_by != user.id and user.role != "admin"):
        raise HTTPException(status_code=404, detail="No such job")
    return job


@router.get("")
def list_jobs(
    user: CurrentUser,
    session: Annotated[Session, Depends(get_session)],
    kind: Literal["provider_export", "ask", "brief"] | None = None,
) -> list[dict[str, Any]]:
    query = select(Job).where(Job.created_by == user.id)
    if kind:
        query = query.where(Job.kind == kind)
    jobs = session.scalars(query.order_by(Job.created_at.desc()).limit(20)).all()
    return [job_view(j) for j in jobs]


@router.get("/{job_id}")
def get_job(
    job_id: uuid.UUID, user: CurrentUser, session: Annotated[Session, Depends(get_session)]
) -> dict[str, Any]:
    return job_view(_own_job(session, job_id, user))


@router.get("/{job_id}/download")
def download(
    job_id: uuid.UUID, user: CurrentUser, session: Annotated[Session, Depends(get_session)]
) -> StreamingResponse:
    job = _own_job(session, job_id, user)
    if job.status != "succeeded" or not job.result or "key" not in job.result:
        raise HTTPException(status_code=409, detail="The export is not ready")
    data = build_storage(get_settings()).read_bytes(job.result["key"])
    filename = job.result.get("filename", f"export-{job.id}.csv")
    return StreamingResponse(
        iter([data]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
