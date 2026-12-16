"""The job worker: `python -m mpr_worker.main`.

Loop: claim the next due job (FOR UPDATE SKIP LOCKED, committed at once so the lock is visible),
run its handler outside any transaction, then record success or failure in a new transaction.
Failures are retried up to 2 times with backoff (mpr_common.jobs). Every few loops, jobs whose
worker died are requeued. SIGTERM finishes the current job, then exits. Several workers can run
side by side.
"""

from __future__ import annotations

import logging
import os
import signal
import socket
import time
import traceback
from collections.abc import Mapping
from decimal import Decimal

from sqlalchemy.orm import Session, sessionmaker

from mpr_common import jobs
from mpr_common.db import get_engine
from mpr_common.settings import get_settings
from mpr_common.storage import build_storage
from mpr_worker.handlers import HANDLERS, Context, Handler

log = logging.getLogger("mpr_worker")
STALE_CHECK_EVERY = 30  # loops


def worker_name() -> str:
    return f"{socket.gethostname()}:{os.getpid()}"


def run_once(
    sessions: sessionmaker[Session], ctx: Context, handlers: Mapping[str, Handler], name: str
) -> bool:
    """Process at most one job. Returns True if a job was processed."""
    with sessions() as session:
        job = jobs.claim(session, name, list(handlers))
        session.commit()
    if job is None:
        return False
    log.info("job %s (%s) attempt %d/%d", job.id, job.kind, job.attempts, job.max_attempts)
    started = time.perf_counter()
    try:
        outcome = handlers[job.kind](job, ctx)
    except Exception as e:
        ms = int((time.perf_counter() - started) * 1000)
        error = f"{type(e).__name__}: {e}"
        log.warning("job %s failed in %d ms: %s", job.id, ms, error)
        log.debug("%s", traceback.format_exc())
        with sessions() as session:
            job = session.merge(job)
            retry = jobs.fail(session, job, error, ms, getattr(e, "cost_usd", Decimal(0)))
            session.commit()
        log.info(
            "job %s %s", job.id, f"will retry at {job.run_after}" if retry else "failed for good"
        )
        return True
    ms = int((time.perf_counter() - started) * 1000)
    with sessions() as session:
        job = session.merge(job)
        jobs.complete(session, job, outcome, ms)
        session.commit()
    log.info("job %s succeeded in %d ms (cost $%s)", job.id, ms, outcome.cost_usd)
    return True


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = get_settings()
    engine = get_engine()
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    ctx = Context(engine=engine, storage=build_storage(settings), settings=settings)
    name = worker_name()
    stopping = False

    def stop(signum: int, _frame: object) -> None:
        nonlocal stopping
        stopping = True
        log.info("signal %d: finishing the current job, then stopping", signum)

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    log.info("worker %s started; handles %s", name, sorted(HANDLERS))
    loops = 0
    while not stopping:
        loops += 1
        if loops % STALE_CHECK_EVERY == 1:
            with sessions() as session:
                n = jobs.requeue_stale(session, settings.worker_job_timeout_seconds)
                session.commit()
            if n:
                log.warning("requeued %d stale job(s)", n)
        try:
            busy = run_once(sessions, ctx, HANDLERS, name)
        except Exception:
            log.exception("worker loop error; backing off")
            busy = False
        if not busy:
            time.sleep(settings.worker_poll_seconds)
    log.info("worker %s stopped", name)


if __name__ == "__main__":
    main()
