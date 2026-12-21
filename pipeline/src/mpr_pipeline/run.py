"""Run one pipeline job and record it: the entry point on the laptop and in the Fargate task.

    python -m mpr_pipeline.run monthly_job
    python -m mpr_pipeline.run scoring_job --config '{"ops": {"provider_scores": {"config": {"force": true}}}}'

Around the Dagster job it:
  1. back-fills metered Snowflake credits of earlier runs (Snowflake's hourly metering view lags
     by up to 3 hours, so a run can't meter itself). Each metered hour is split across the runs
     active in it, by their seconds in that hour;
  2. inserts a 'running' row into MPR.OPS.PIPELINE_RUNS;
  3. runs the job in this process (logs go to stdout, i.e. CloudWatch in AWS);
  4. records status, duration, failed steps and estimated credits (from this run's own query
     history: warehouse busy time plus the 60 s auto-suspend tail, at the warehouse's rate);
  5. if this run exported the serving tables, refreshes pipeline_runs in that export (and in
     Postgres) so the data health page shows the final status, success or failure;
  6. exits non-zero on failure, which fires the task-failure alert in AWS.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from mpr_common.settings import Settings, get_settings, materialize_private_key
from mpr_pipeline.ops_tables import RUNS_COLUMNS, RUNS_TABLE, create_table_sql

log = logging.getLogger("mpr_pipeline.run")

AUTO_SUSPEND_SECONDS = 60
MIN_BILLED_SECONDS = 60
CREDITS_PER_HOUR = {
    "X-SMALL": 1,
    "SMALL": 2,
    "MEDIUM": 4,
    "LARGE": 8,
    "X-LARGE": 16,
}
METERING_LAG = timedelta(hours=4)


def warehouse_seconds(
    intervals: Sequence[tuple[datetime, datetime]], auto_suspend: int = AUTO_SUSPEND_SECONDS
) -> float:
    """Billed seconds for query intervals on one warehouse.

    Queries closer than the auto-suspend delay share one resume; each resume is billed from its
    first query until auto-suspend after its last one, with Snowflake's 60-second minimum.
    """
    total = 0.0
    block_start: datetime | None = None
    block_end: datetime | None = None
    for start, end in sorted(intervals):
        if block_end is not None and (start - block_end).total_seconds() <= auto_suspend:
            block_end = max(block_end, end)
            continue
        if block_start is not None and block_end is not None:
            total += max(
                MIN_BILLED_SECONDS, (block_end - block_start).total_seconds() + auto_suspend
            )
        block_start, block_end = start, end
    if block_start is not None and block_end is not None:
        total += max(MIN_BILLED_SECONDS, (block_end - block_start).total_seconds() + auto_suspend)
    return total


def _connect(settings: Settings) -> Any:
    from mpr_pipeline.resources import snowflake_resource

    return snowflake_resource(settings).get_connection()


def ensure_runs_table(cur: Any) -> None:
    cur.execute(create_table_sql(RUNS_TABLE, RUNS_COLUMNS))
    cur.execute(f"alter table {RUNS_TABLE} add column if not exists NOTE VARCHAR")  # M7


def annotate(cur: Any, run_key: str, note: str) -> str:
    """Attach an explanation to a run (a full run key or a unique prefix of one)."""
    cur.execute(f"select run_key from {RUNS_TABLE} where startswith(run_key, %s)", (run_key,))
    keys = [r[0] for r in cur.fetchall()]
    if len(keys) != 1:
        raise SystemExit(f"{len(keys)} runs match {run_key!r}; give a longer key")
    cur.execute(
        f"update {RUNS_TABLE} set note = %s where run_key = %s", (note.strip() or None, keys[0])
    )
    return str(keys[0])


def estimate_credits(cur: Any, settings: Settings, start: datetime, end: datetime) -> float | None:
    wh = settings.snowflake_pipeline_warehouse
    cur.execute(f"SHOW WAREHOUSES LIKE '{wh}'")
    names = [d[0].lower() for d in cur.description]
    row = cur.fetchone()
    size = (
        str(dict(zip(names, row, strict=True)).get("size", "X-Small")).upper() if row else "X-SMALL"
    )
    rate = CREDITS_PER_HOUR.get(size.replace("XSMALL", "X-SMALL"), 1)
    cur.execute(
        "select start_time, end_time from table(MPR.INFORMATION_SCHEMA.QUERY_HISTORY_BY_USER("
        "USER_NAME => %s, END_TIME_RANGE_START => %s::timestamp_ltz, "
        "END_TIME_RANGE_END => %s::timestamp_ltz, RESULT_LIMIT => 10000)) "
        "where warehouse_name = %s and warehouse_size is not null",
        (settings.snowflake_pipeline_user, start.isoformat(), end.isoformat(), wh),
    )
    intervals = [(r[0], r[1]) for r in cur.fetchall() if r[0] and r[1]]
    return round(warehouse_seconds(intervals) / 3600 * rate, 4)


LOST_AFTER_HOURS = 6


def mark_lost_runs(cur: Any) -> None:
    """A process killed from outside (out of memory, task stopped) never records its end."""
    cur.execute(
        f"update {RUNS_TABLE} set status = 'lost', error = coalesce(error, "
        "'no end recorded: the process was killed (for example out of memory) or crashed') "
        f"where status = 'running' and started_at < dateadd('hour', -{LOST_AFTER_HOURS}, current_timestamp())"
    )


def allocate_hours(
    runs: Sequence[tuple[str, datetime, datetime]], hours: dict[datetime, float]
) -> dict[str, float]:
    """Split each metered hour's credits across the runs active in it, by seconds of overlap.

    Several short runs in one hour share that hour's credits instead of each being given all of
    it. Credits of an hour in which no recorded run was active are not assigned to any run.
    """
    out = {key: 0.0 for key, _, _ in runs}
    for hour, credits in hours.items():
        end = hour + timedelta(hours=1)
        overlap = {
            key: max(0.0, (min(finished, end) - max(started, hour)).total_seconds())
            for key, started, finished in runs
        }
        total = sum(overlap.values())
        if total <= 0:
            continue
        for key, seconds in overlap.items():
            out[key] += credits * seconds / total
    return out


def backfill_metered(cur: Any, settings: Settings, *, recompute: bool = False) -> int:
    """Metered credits (WAREHOUSE_METERING_HISTORY) for finished runs old enough to be metered.

    Metering is hourly and includes any other use of the pipeline warehouse in those hours; each
    hour is split across the runs active in it (allocate_hours). A run killed without an end
    time can't be placed, so its usage falls to the runs it overlapped. recompute=True refills
    every metered run (after a change to the rule).
    """
    cutoff = datetime.now(UTC) - METERING_LAG
    cur.execute(
        f"select run_key, started_at, finished_at from {RUNS_TABLE} "
        "where finished_at is not null and finished_at < %s::timestamp_tz"
        + ("" if recompute else " and credits_metered is null"),
        (cutoff.isoformat(),),
    )
    pending = cur.fetchall()
    if not pending:
        return 0
    lo = min(r[1] for r in pending)
    hi = max(r[2] for r in pending)
    # every finished run sharing those hours takes its part, metered already or not
    cur.execute(
        f"select run_key, started_at, finished_at from {RUNS_TABLE} where finished_at is not null "
        "and finished_at >= date_trunc('hour', %s::timestamp_tz) and started_at < %s::timestamp_tz",
        (lo.isoformat(), hi.isoformat()),
    )
    runs = [(r[0], r[1], r[2]) for r in cur.fetchall()]
    cur.execute(
        "select start_time, sum(credits_used) from SNOWFLAKE.ACCOUNT_USAGE.WAREHOUSE_METERING_HISTORY "
        "where warehouse_name = %s and start_time >= date_trunc('hour', %s::timestamp_tz) "
        "and start_time < %s::timestamp_tz group by start_time",
        (settings.snowflake_pipeline_warehouse, lo.isoformat(), hi.isoformat()),
    )
    hours = {r[0]: float(r[1]) for r in cur.fetchall()}
    shares = allocate_hours(runs, hours)
    for run_key, _, _ in pending:
        cur.execute(
            f"update {RUNS_TABLE} set credits_metered = %s where run_key = %s",
            (round(shares.get(run_key, 0.0), 4), run_key),
        )
    return len(pending)


def _instance() -> Any:
    from dagster import DagsterInstance

    home = os.environ.get("DAGSTER_HOME")
    if home:
        Path(home).mkdir(parents=True, exist_ok=True)
        return DagsterInstance.get()
    return DagsterInstance.ephemeral()


def _failure_details(result: Any) -> tuple[list[str], str | None]:
    steps: list[str] = []
    error: str | None = None
    for event in result.all_events:
        if event.event_type_value == "STEP_FAILURE":
            steps.append(event.step_key or "?")
            if error is None:
                data = event.event_specific_data
                err = getattr(data, "error", None)
                error = (err.message if err else event.message or "")[:1000]
    return steps, error


def refresh_run_in_export(settings: Settings, run_key: str | None) -> None:
    """Re-export pipeline_runs into this run's serving export (run_key None: the latest export,
    after an annotation or a credits refill), and reload it into Postgres."""
    from mpr_common.storage import build_storage
    from mpr_pipeline.postgres_load import load_export
    from mpr_pipeline.resources import snowflake_export_resource
    from mpr_pipeline.serving_export import (
        SERVING_PREFIX,
        ExportedTable,
        export_query,
        read_manifest,
        write_manifest,
    )

    store = build_storage(settings)
    try:
        manifest = read_manifest(store)
    except Exception:
        return
    if (run_key and manifest.run_key != run_key) or "pipeline_runs" not in manifest.tables:
        return
    key = f"{SERVING_PREFIX}/{manifest.export_id}/pipeline_runs.parquet"
    with snowflake_export_resource(settings).get_connection() as conn:
        rows, size, columns = export_query(
            conn.cursor(), "select * from MPR.SERVING.PIPELINE_RUNS", store, key
        )
    manifest.tables["pipeline_runs"] = ExportedTable(
        "pipeline_runs", key, store.uri(key), rows, size, columns
    )
    write_manifest(store, manifest)
    if settings.postgres_host:
        load_export(settings, store, manifest, ["pipeline_runs"])


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run and record one Dagster job.")
    parser.add_argument("job", nargs="?", default="monthly_job")
    parser.add_argument("--config", default="", help="Dagster run config as JSON")
    parser.add_argument(
        "--recompute-metered",
        action="store_true",
        help="only refill metered credits of all earlier runs (no job runs)",
    )
    parser.add_argument(
        "--annotate",
        nargs=2,
        metavar=("RUN_KEY", "NOTE"),
        help="only attach an explanation to a run (shown on the data health page)",
    )
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        stream=sys.stdout,
    )
    materialize_private_key()
    settings = get_settings()
    if args.recompute_metered or args.annotate:
        with _connect(settings) as conn:
            cur = conn.cursor()
            ensure_runs_table(cur)
            if args.recompute_metered:
                n = backfill_metered(cur, settings, recompute=True)
                log.info(f"metered credits recomputed for {n} run(s)")
            if args.annotate:
                key = annotate(cur, *args.annotate)
                log.info(f"note attached to run {key}")
        refresh_run_in_export(settings, None)  # so the data health page shows it
        return 0
    if settings.aws_profile:  # boto3 reads it when its first session is created
        os.environ.setdefault("AWS_PROFILE", settings.aws_profile)
    if args.job == "postgres_load":
        # The latest serving export from S3 into Postgres, with no Snowflake (M8: `make app-load`
        # fills a new or restored RDS). Not a Dagster job, so not in OPS.PIPELINE_RUNS.
        from mpr_common.storage import build_storage
        from mpr_pipeline.postgres_load import load_export
        from mpr_pipeline.serving_export import read_manifest

        store = build_storage(settings)
        manifest = read_manifest(store)
        log.info(f"loading export {manifest.export_id} into {settings.postgres_host}")
        for r in load_export(settings, store, manifest):
            log.info(f"  {r['table']}: {r['rows']:,} rows in {r['seconds']}s")
        return 0

    from mpr_pipeline.definitions import defs

    job = defs.get_job_def(args.job)
    run_key = str(uuid.uuid4())
    started_at = datetime.now(UTC)
    t0 = time.monotonic()
    log.info(
        f"run {run_key}: job {args.job}, env {settings.env}, image {settings.image_tag or '-'}, "
        f"git {settings.git_sha or '-'}"
    )
    with _connect(settings) as conn:
        cur = conn.cursor()
        cur.execute(f"ALTER SESSION SET QUERY_TAG = 'mpr:{run_key}:run'")
        ensure_runs_table(cur)
        mark_lost_runs(cur)
        try:
            n = backfill_metered(cur, settings)
            if n:
                log.info(f"metered credits filled in for {n} earlier run(s)")
        except Exception as e:  # never block a run on bookkeeping
            log.warning(f"metered-credit backfill failed: {type(e).__name__}: {e}")
        cur.execute(
            f"insert into {RUNS_TABLE} (run_key, job, env, status, started_at, image_tag, git_sha) "
            "values (%s, %s, %s, 'running', %s::timestamp_tz, %s, %s)",
            (
                run_key,
                args.job,
                settings.env,
                started_at.isoformat(),
                settings.image_tag,
                settings.git_sha,
            ),
        )

    run_config = json.loads(args.config) if args.config else None
    status: str = "failure"
    failed_steps: list[str] = []
    error: str | None = None
    try:
        result = job.execute_in_process(
            run_config=run_config,
            instance=_instance(),
            run_id=run_key,
            raise_on_error=False,
            tags={"mpr/env": settings.env, "mpr/image": settings.image_tag or "local"},
        )
        status = "success" if result.success else "failure"
        failed_steps, error = _failure_details(result)
    except Exception as e:
        error = f"{type(e).__name__}: {e}"[:1000]
        log.exception("the job could not run")
    finished_at = datetime.now(UTC)
    seconds = round(time.monotonic() - t0, 1)

    credits: float | None = None
    with _connect(settings) as conn:
        cur = conn.cursor()
        cur.execute(f"ALTER SESSION SET QUERY_TAG = 'mpr:{run_key}:run'")
        try:
            credits = estimate_credits(cur, settings, started_at, finished_at)
        except Exception as e:
            log.warning(f"credit estimate failed: {type(e).__name__}: {e}")
        cur.execute(
            f"update {RUNS_TABLE} set status = %s, finished_at = %s::timestamp_tz, seconds = %s, "
            "credits_estimated = %s, failed_steps = %s, error = %s where run_key = %s",
            (
                status,
                finished_at.isoformat(),
                seconds,
                credits,
                ", ".join(failed_steps) or None,
                error,
                run_key,
            ),
        )
    # Also after a failure: a run can fail after its export (e.g. the Postgres load), and the
    # exported pipeline_runs would otherwise show it as running forever. refresh_run_in_export
    # does nothing unless this run made the latest export.
    try:
        refresh_run_in_export(settings, run_key)
    except Exception as e:
        log.warning(f"could not refresh pipeline_runs in the export: {type(e).__name__}: {e}")
    log.info(
        f"run {run_key}: {status} in {seconds / 60:.1f} min, about {credits} Snowflake credits"
        + (f"; failed steps: {', '.join(failed_steps)}" if failed_steps else "")
    )
    return 0 if status == "success" else 1


if __name__ == "__main__":
    sys.exit(main())
