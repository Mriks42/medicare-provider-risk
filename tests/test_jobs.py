"""The Postgres job queue: SKIP LOCKED claims, retries with backoff, stale jobs, the worker loop."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import update
from sqlalchemy.orm import Session, sessionmaker

from mpr_common import jobs
from mpr_common.jobs import Outcome, backoff


@pytest.fixture
def sessions(app_db: dict[str, Any]) -> sessionmaker[Session]:
    from mpr_common.db import get_engine
    from mpr_common.models import Job

    factory = sessionmaker(bind=get_engine(), expire_on_commit=False)
    with factory() as s:  # each test starts with an empty queue
        s.query(Job).delete()
        s.commit()
    return factory


def _enqueue(sessions: sessionmaker[Session], kind: str = "t", **payload: Any) -> Any:
    with sessions() as s:
        job = jobs.enqueue(s, kind, payload)
        s.commit()
        return job.id


def _due_now(sessions: sessionmaker[Session], job_id: Any) -> None:
    """Skip the backoff wait in tests."""
    from mpr_common.models import Job

    with sessions() as s:
        s.execute(
            update(Job)
            .where(Job.id == job_id)
            .values(run_after=datetime.now(UTC) - timedelta(seconds=1))
        )
        s.commit()


def test_backoff_grows_exponentially() -> None:
    assert backoff(1) == timedelta(seconds=10) and backoff(2) == timedelta(seconds=40)


def test_two_workers_never_claim_the_same_job(sessions: sessionmaker[Session]) -> None:
    a, b = _enqueue(sessions), _enqueue(sessions)
    s1, s2 = sessions(), sessions()
    try:
        j1 = jobs.claim(s1, "w1")  # transaction still open: its row lock is held
        j2 = jobs.claim(s2, "w2")  # SKIP LOCKED: takes the other job instead of waiting
        assert j1 is not None and j2 is not None and {j1.id, j2.id} == {a, b}
        assert jobs.claim(sessions(), "w3") is None  # nothing left
        assert j1.status == "running" and j1.attempts == 1 and j1.locked_by == "w1"
    finally:
        s1.rollback()
        s2.rollback()
        s1.close()
        s2.close()


def test_claim_respects_run_after_and_kinds(sessions: sessionmaker[Session]) -> None:
    from mpr_common.models import Job

    later = _enqueue(sessions, kind="export")
    with sessions() as s:
        s.execute(
            update(Job)
            .where(Job.id == later)
            .values(run_after=datetime.now(UTC) + timedelta(hours=1))
        )
        s.commit()
    other = _enqueue(sessions, kind="brief")
    with sessions() as s:
        assert (
            jobs.claim(s, "w", ["export"]) is None
        )  # the export isn't due, the brief isn't asked for
        job = jobs.claim(s, "w", ["brief", "export"])
        assert job is not None and job.id == other


def test_failure_is_retried_twice_then_fails_for_good(sessions: sessionmaker[Session]) -> None:
    job_id = _enqueue(sessions)
    for attempt in (1, 2, 3):
        with sessions() as s:
            job = jobs.claim(s, "w")
            assert job is not None and job.attempts == attempt
            retry = jobs.fail(s, job, f"boom {attempt}", duration_ms=5, cost_usd=Decimal("0.01"))
            s.commit()
            assert retry is (attempt < 3)
            if retry:
                assert job.status == "queued" and job.run_after > datetime.now(UTC) + timedelta(
                    seconds=5
                )
        _due_now(sessions, job_id)
    with sessions() as s:
        from mpr_common.models import Job

        job = s.get(Job, job_id)
        assert job is not None and job.status == "failed" and job.error == "boom 3"
        assert job.finished_at is not None and job.cost_usd == Decimal("0.03")
        assert jobs.claim(s, "w") is None


def test_success_after_a_retry_records_duration_and_cost(sessions: sessionmaker[Session]) -> None:
    job_id = _enqueue(sessions)
    with sessions() as s:
        job = jobs.claim(s, "w")
        assert job is not None
        jobs.fail(s, job, "temporary", duration_ms=3)
        s.commit()
    _due_now(sessions, job_id)
    with sessions() as s:
        job = jobs.claim(s, "w")
        assert job is not None and job.attempts == 2
        jobs.complete(
            s, job, Outcome(result={"ok": True}, cost_usd=Decimal("0.002"), input_tokens=10), 42
        )
        s.commit()
        assert job.status == "succeeded" and job.error is None and job.duration_ms == 42
        assert job.result == {"ok": True} and job.input_tokens == 10 and job.locked_by is None


def test_stale_running_jobs_are_requeued(sessions: sessionmaker[Session]) -> None:
    from mpr_common.models import Job

    job_id = _enqueue(sessions)
    with sessions() as s:
        assert jobs.claim(s, "dead-worker") is not None
        s.commit()
    with sessions() as s:
        s.execute(
            update(Job)
            .where(Job.id == job_id)
            .values(locked_at=datetime.now(UTC) - timedelta(hours=1))
        )
        s.commit()
        assert jobs.requeue_stale(s, timeout_seconds=900) == 1
        s.commit()
        job = s.get(Job, job_id)
        assert job is not None and job.status == "queued" and "dead-worker" in (job.error or "")


def test_worker_loop_retries_a_flaky_handler(sessions: sessionmaker[Session]) -> None:
    from mpr_common.models import Job
    from mpr_worker.handlers import Context
    from mpr_worker.main import run_once

    calls = {"n": 0}

    def flaky(job: Any, ctx: Any) -> Outcome:
        calls["n"] += 1
        if calls["n"] < 3:
            raise RuntimeError(f"flaky {calls['n']}")
        return Outcome(result={"done": True})

    job_id = _enqueue(sessions, kind="flaky")
    ctx = Context(engine=None, storage=None, settings=None)  # type: ignore[arg-type]
    for _ in range(3):
        assert run_once(sessions, ctx, {"flaky": flaky}, "w")
        _due_now(sessions, job_id)
    assert not run_once(sessions, ctx, {"flaky": flaky}, "w")  # queue is empty
    with sessions() as s:
        job = s.get(Job, job_id)
        assert job is not None and job.status == "succeeded" and job.attempts == 3
