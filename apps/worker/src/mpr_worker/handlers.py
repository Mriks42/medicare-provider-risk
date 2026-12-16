"""Job handlers: kind -> function(job, context) -> Outcome. A handler raises to fail the attempt.

M6 has one non-AI job, `provider_export`: the filtered risk list as CSV (an investigator's work
list), written to storage (./data/exports locally, the lake in AWS). M7 adds the LLM jobs.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import Engine, text

from mpr_common.jobs import Outcome
from mpr_common.masking import mask_rows
from mpr_common.models import Job
from mpr_common.risk_list import EXPORT_COLUMNS, list_filters
from mpr_common.settings import Settings
from mpr_common.storage import Storage

DISCLAIMER = "# Prioritization for investigators, not a fraud verdict."


@dataclass
class Context:
    engine: Engine
    storage: Storage
    settings: Settings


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


HANDLERS: dict[str, Handler] = {"provider_export": provider_export}
