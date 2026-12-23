"""The job worker: `python -m mpr_worker.main`.

Loop: claim the next due job (FOR UPDATE SKIP LOCKED, committed at once so the lock is visible),
run its handler outside any transaction, then record success or failure in a new transaction.
Failures are retried up to 2 times with backoff (mpr_common.jobs). Every few loops, jobs whose
worker died are requeued. SIGTERM finishes the current job, then exits. Several workers can run
side by side.

Heartbeat (M7): every HEARTBEAT_SECONDS the worker upserts app.workers with the job kinds it runs.
The API offers AI features only while a worker that runs them has a fresh heartbeat. The AI kinds
are re-evaluated every few minutes, so a new guidance index is picked up without a restart.
"""

from __future__ import annotations

import logging
import os
import signal
import socket
import time
import traceback
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from mpr_common import jobs
from mpr_common.db import get_engine
from mpr_common.models import Worker
from mpr_common.settings import get_settings
from mpr_common.storage import build_storage
from mpr_worker.handlers import Context, Handler, build_handlers

log = logging.getLogger("mpr_worker")
STALE_CHECK_EVERY = 30  # loops
HEARTBEAT_SECONDS = 15.0
RECHECK_KINDS_SECONDS = 300.0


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


def heartbeat(
    sessions: sessionmaker[Session], name: str, kinds: list[str], started: datetime,
    info: dict[str, Any],
) -> None:  # fmt: skip
    now = datetime.now(UTC)
    stmt = insert(Worker).values(
        name=name, kinds=sorted(kinds), started_at=started, heartbeat_at=now, info=info
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=[Worker.name],
        set_={"kinds": stmt.excluded.kinds, "heartbeat_at": now, "info": stmt.excluded.info},
    )
    with sessions() as session:
        session.execute(stmt)
        session.commit()


def make_ai_runtime(ctx: Context) -> Any:
    try:
        from mpr_worker.ai import AIRuntime

        return AIRuntime(ctx.settings, ctx.engine)
    except Exception:  # AI is optional: the export job must keep working
        log.exception("AI runtime unavailable; running without AI jobs")
        return None


def warm_up(ai: Any, kinds: Iterable[str]) -> None:
    """Load the embedding model before the first job. On the AWS worker (0.25 vCPU) importing
    torch and loading the model takes about 30 s, which otherwise lands on the first Ask-the-data
    question or brief after every start (51 s in the M8 smoke test)."""
    if ai is None or not {"ask", "brief"} & set(kinds):
        return
    started = time.monotonic()
    try:
        ai.embedder.embed(["warm-up"], query=True)
    except Exception:  # the first AI job will try again
        log.exception("embedding model warm-up failed")
        return
    log.info("embedding model loaded in %.1f s", time.monotonic() - started)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = get_settings()
    engine = get_engine()
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    ctx = Context(engine=engine, storage=build_storage(settings), settings=settings)
    ctx.ai = make_ai_runtime(ctx)
    handlers, why_off = build_handlers(ctx)
    warm_up(ctx.ai, handlers)
    name = worker_name()
    started = datetime.now(UTC)
    stopping = False

    def stop(signum: int, _frame: object) -> None:
        nonlocal stopping
        stopping = True
        log.info("signal %d: finishing the current job, then stopping", signum)

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    log.info("worker %s started; handles %s; off: %s", name, sorted(handlers), why_off or "-")
    loops = 0
    last_beat = 0.0
    last_kinds = time.monotonic()
    while not stopping:
        loops += 1
        now = time.monotonic()
        if now - last_kinds > RECHECK_KINDS_SECONDS:
            new, why_off = build_handlers(ctx)
            if set(new) != set(handlers):
                log.info("job kinds changed: %s -> %s", sorted(handlers), sorted(new))
            handlers, last_kinds = new, now
        if now - last_beat > HEARTBEAT_SECONDS:
            try:
                heartbeat(sessions, name, list(handlers), started, {"off": why_off})
            except Exception:
                log.exception("heartbeat failed")
            last_beat = now
        try:
            # inside the try: a database that is down (or not bootstrapped yet) means back off and
            # retry, not crash, so ECS doesn't count failed tasks against the deployment
            if loops % STALE_CHECK_EVERY == 1:
                with sessions() as session:
                    n = jobs.requeue_stale(session, settings.worker_job_timeout_seconds)
                    session.commit()
                if n:
                    log.warning("requeued %d stale job(s)", n)
            busy = run_once(sessions, ctx, handlers, name)
        except Exception:
            log.exception("worker loop error; backing off")
            busy = False
        if not busy:
            time.sleep(settings.worker_poll_seconds)
    with sessions() as session:  # leave no stale capability behind
        session.query(Worker).filter(Worker.name == name).delete()
        session.commit()
    log.info("worker %s stopped", name)


if __name__ == "__main__":
    main()
