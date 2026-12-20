"""Job handlers: kind -> function(job, context) -> Outcome. A handler raises to fail the attempt.

`provider_export` (M6): the filtered risk list as CSV (an investigator's work list), written to
storage (./data/exports locally, the lake in AWS).
`ask` and `brief` (M7): the AI jobs in ai.py, registered only when this worker can run them.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from sqlalchemy import Engine, text

from mpr_common.jobs import Outcome
from mpr_common.masking import mask_rows
from mpr_common.models import Job
from mpr_common.risk_list import EXPORT_COLUMNS, list_filters
from mpr_common.settings import Settings
from mpr_common.storage import Storage

if TYPE_CHECKING:
    from mpr_worker.ai import AIRuntime

DISCLAIMER = "# Prioritization for investigators, not a fraud verdict."


@dataclass
class Context:
    engine: Engine
    storage: Storage
    settings: Settings
    ai: AIRuntime | None = None


Handler = Callable[[Job, Context], Outcome]


def provider_export(job: Job, ctx: Context) -> Outcome:
    p = job.payload or {}
    where, params = list_filters(
        p.get("state"), p.get("specialty"), p.get("tier"), p.get("q"), p.get("excluded")
    )
    limit = max(1, min(int(p.get("limit") or 1000), ctx.settings.export_max_rows))
    sql = (
        f"select {', '.join(EXPORT_COLUMNS)} from serving.provider_risk {where} "
        "order by rank, npi limit :limit"
    )
    with ctx.engine.connect() as conn:
        rows = [dict(r._mapping) for r in conn.execute(text(sql), {**params, "limit": limit})]
    rows = mask_rows(rows)
    buf = io.StringIO()
    buf.write(DISCLAIMER + "\n")
    writer = csv.DictWriter(buf, fieldnames=EXPORT_COLUMNS, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    data = buf.getvalue().encode()
    key = f"exports/{job.id}.csv"
    ctx.storage.write_bytes(key, data, "text/csv")
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M")
    return Outcome(
        result={
            "key": key,
            "filename": f"risk-list-{stamp}.csv",
            "rows": len(rows),
            "bytes": len(data),
            "filters": {k: v for k, v in p.items() if v not in (None, "")},
        }
    )


def ask(job: Job, ctx: Context) -> Outcome:
    from mpr_worker.ai import run_ask

    if ctx.ai is None:
        raise RuntimeError("AI is not configured on this worker")
    return run_ask(job, ctx.ai)


def brief(job: Job, ctx: Context) -> Outcome:
    from mpr_worker.ai import run_brief

    if ctx.ai is None:
        raise RuntimeError("AI is not configured on this worker")
    return run_brief(job, ctx.ai)


HANDLERS: dict[str, Handler] = {"provider_export": provider_export}
AI_HANDLERS: dict[str, Handler] = {"ask": ask, "brief": brief}


def build_handlers(ctx: Context) -> tuple[dict[str, Handler], dict[str, str]]:
    """The handlers this worker runs: the CSV export always, AI jobs when they can run. Also
    returns why the missing AI kinds are off (logged, and shown on the data health page)."""
    handlers = dict(HANDLERS)
    if ctx.ai is None:
        return handlers, {k: "AI runtime not created" for k in AI_HANDLERS}
    kinds, why = ctx.ai.kinds()
    for kind in kinds:
        handlers[kind] = AI_HANDLERS[kind]
    return handlers, why
