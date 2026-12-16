"""The Postgres job queue (app.jobs): enqueue from the API, claim/complete/fail from workers.

- claim: one statement, `UPDATE ... WHERE id = (SELECT id ... FOR UPDATE SKIP LOCKED LIMIT 1)`,
  so any number of workers can poll the same table and never take the same job.
- fail: a job gets max_attempts tries (1 + 2 retries). Until then it goes back to `queued` with
  run_after pushed out by an exponential backoff (BACKOFF_SECONDS * 4^(attempt-1): 10 s, 40 s).
- requeue_stale: a job left `running` longer than the timeout (its worker died) counts as a
  failed attempt.
Every attempt records duration, and the final state records cost and tokens (M7 LLM jobs).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from mpr_common.models import Job

BACKOFF_SECONDS = 10.0
BACKOFF_FACTOR = 4.0

CLAIM_SQL = text(
    """
    update app.jobs
    set status = 'running',
        attempts = attempts + 1,
        locked_by = :worker,
        locked_at = now(),
        started_at = coalesce(started_at, now())
    where id = (
        select id from app.jobs
        where status = 'queued' and run_after <= now()
          and (cast(:kinds as text[]) is null or kind = any(cast(:kinds as text[])))
        order by run_after, created_at
        for update skip locked
        limit 1
    )
    returning id
    """
)


def backoff(attempt: int) -> timedelta:
    """Delay before the next try after `attempt` failed tries (1 -> 10 s, 2 -> 40 s)."""
    return timedelta(seconds=BACKOFF_SECONDS * BACKOFF_FACTOR ** max(attempt - 1, 0))


def enqueue(
    session: Session,
    kind: str,
    payload: dict[str, Any],
    *,
    user_id: int | None = None,
    max_attempts: int = 3,
) -> Job:
    job = Job(
        id=uuid.uuid4(),
        kind=kind,
        status="queued",
        payload=payload,
        created_by=user_id,
        max_attempts=max_attempts,
        attempts=0,
        cost_usd=Decimal(0),
    )
    session.add(job)
    session.flush()
    return job


def claim(session: Session, worker: str, kinds: list[str] | None = None) -> Job | None:
    """Take the next due job (or None). Commit right after, so the lock is visible to others."""
    row = session.execute(CLAIM_SQL, {"worker": worker, "kinds": kinds}).first()
    if row is None:
        return None
    return session.get(Job, row[0], populate_existing=True)


@dataclass
class Outcome:
    result: dict[str, Any] = field(default_factory=dict)
    cost_usd: Decimal = Decimal(0)
    input_tokens: int | None = None
    output_tokens: int | None = None


def complete(session: Session, job: Job, outcome: Outcome, duration_ms: int) -> None:
    job.status = "succeeded"
    job.result = outcome.result
    job.error = None
    job.finished_at = datetime.now(UTC)
    job.duration_ms = duration_ms
    job.cost_usd = (job.cost_usd or Decimal(0)) + outcome.cost_usd
    job.input_tokens = outcome.input_tokens
    job.output_tokens = outcome.output_tokens
    job.locked_by = None
    job.locked_at = None


def fail(
    session: Session, job: Job, error: str, duration_ms: int, cost_usd: Decimal = Decimal(0)
) -> bool:
    """Record a failed try. Returns True if the job will be retried."""
    job.error = error[:4000]
    job.duration_ms = duration_ms
    job.cost_usd = (job.cost_usd or Decimal(0)) + cost_usd
    job.locked_by = None
    job.locked_at = None
    if job.attempts < job.max_attempts:
        job.status = "queued"
        job.run_after = datetime.now(UTC) + backoff(job.attempts)
        return True
    job.status = "failed"
    job.finished_at = datetime.now(UTC)
    return False


def requeue_stale(session: Session, timeout_seconds: int) -> int:
    """Jobs whose worker vanished: retry them (or fail them if out of attempts)."""
    cutoff = datetime.now(UTC) - timedelta(seconds=timeout_seconds)
    stale = session.scalars(
        select(Job)
        .where(Job.status == "running", Job.locked_at < cutoff)
        .with_for_update(skip_locked=True)
    ).all()
    for job in stale:
        fail(session, job, f"worker {job.locked_by} stopped responding", duration_ms=0)
    return len(stale)


def cancel_queued(session: Session, job_id: uuid.UUID) -> bool:
    res = session.execute(
        update(Job)
        .where(Job.id == job_id, Job.status == "queued")
        .values(status="failed", error="cancelled", finished_at=datetime.now(UTC))
    )
    return bool(res.rowcount)  # type: ignore[attr-defined]
