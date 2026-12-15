"""Dagster asset `npi_matching`: find NPIs for LEIE exclusions that don't carry one.

Scope: individuals in CLEAN.LEIE_EXCLUSIONS with no LEIE NPI, excluded on or after
`excluded_since` (default: 1 January of the year after the first dev year, so the label windows
of the loaded billing years are covered), fraud-related types only unless configured otherwise.

Validation, two tests on a deterministic sample of LEIE individuals that DO carry an NPI:
  1. Re-match pretending the NPI is missing; compare with the true NPI. This measures how often a
     confidence level is right when the person IS in the registry.
  2. Impostor test: re-match with the true NPI hidden from every registry answer. Anything the
     matcher still returns is the wrong person. Most exclusions we really match never had an NPI,
     so this false-match rate is what decides how trustworthy a match is in practice.

Outputs (replaced on every run; the API cache makes reruns free):
  MPR.CLEAN.LEIE_NPI_MATCH_RESULTS  one row per searched exclusion (read by dbt)
  MPR.OPS.NPI_MATCH_VALIDATION      one row per validation record, with the true NPI
  MPR.RAW.NPI_REGISTRY_CACHE        every API response (append-only), also in the lake
"""

import json
import time
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import dagster as dg
from dagster_snowflake import SnowflakeResource
from pydantic import Field

from mpr_common import http
from mpr_common.settings import get_settings
from mpr_pipeline.assets.loading import markdown_table
from mpr_pipeline.matching.cache import (
    CACHE_COLUMNS,
    CACHE_TABLE,
    LOAD_CACHE_SQL,
    LakeSnowflakeCache,
)
from mpr_pipeline.matching.registry import (
    BudgetExhausted,
    HiddenNpiView,
    NpiRegistryClient,
    Registry,
    match_record,
)
from mpr_pipeline.matching.scoring import HIGH, LOW, MEDIUM, NONE, LeieRecord, MatchResult
from mpr_pipeline.resources import StorageResource
from mpr_pipeline.snowflake_load import sql_literal
from mpr_pipeline.snowflake_write import replace_table, write_rows

RESULTS_TABLE = "MPR.CLEAN.LEIE_NPI_MATCH_RESULTS"
VALIDATION_TABLE = "MPR.OPS.NPI_MATCH_VALIDATION"
LEVELS = [HIGH, MEDIUM, LOW, NONE]

RESULT_COLUMNS: dict[str, str] = {
    "exclusion_id": "VARCHAR",
    "matched_npi": "VARCHAR",
    "confidence": "VARCHAR",
    "strategy": "VARCHAR",
    "candidates_returned": "NUMBER",
    "name_matches": "NUMBER",
    "name_match": "VARCHAR",
    "middle_match": "VARCHAR",
    "state_match": "BOOLEAN",
    "city_match": "BOOLEAN",
    "specialty_match": "VARCHAR",
    "candidate_name": "VARCHAR",
    "candidate_taxonomy": "VARCHAR",
    "reason": "VARCHAR",
    "query_keys": "VARCHAR",
    "candidates_json": "VARCHAR",
    "matcher_version": "VARCHAR",
    "matched_at": "TIMESTAMP_TZ",
    "run_id": "VARCHAR",
}
VALIDATION_COLUMNS: dict[str, str] = {
    **{k: v for k, v in RESULT_COLUMNS.items() if k != "candidates_json"},
    "true_npi": "VARCHAR",
    "correct": "BOOLEAN",
    "true_npi_returned": "BOOLEAN",
    "excl_type": "VARCHAR",
    "excl_date": "DATE",
    "general_category": "VARCHAR",
    "specialty": "VARCHAR",
    "impostor_confidence": "VARCHAR",
    "impostor_npi": "VARCHAR",
    "impostor_reason": "VARCHAR",
}
# New API answers are written to the lake at once (crash-safe) and indexed in Snowflake in
# batches. Large batches keep the warehouse asleep: at 200, M2's first run woke it ~47 times.
CACHE_FLUSH_BATCH = 2500

RECORDS_SQL = """
select exclusion_id, last_name, first_name, middle_name, state, city, general_category,
       specialty, npi, excl_type, excl_date
from MPR.CLEAN.LEIE_EXCLUSIONS
where is_individual
  and excl_date >= {since}
  and ({fraud_only} = false or fraud_related)
  and npi is {npi_null}
order by {order}
{limit}
"""


class NpiMatchingConfig(dg.Config):
    excluded_since: str = Field(
        default="",
        description=(
            "YYYY-MM-DD. Empty: 1 January of the year after the earliest billing year loaded "
            "(2014-01-01 with all CMS years), so every label window is covered."
        ),
    )
    fraud_related_only: bool = Field(
        default=True, description="Only exclusion types flagged fraud_related in the seed."
    )
    validation_sample: int = Field(
        default=500, description="LEIE individuals WITH an NPI to re-match as a check (0 = none)."
    )
    max_api_calls: int = Field(
        default=0, description="Stop after this many API calls (0 = no limit). For trial runs."
    )


def _records_sql(since: str, fraud_only: bool, *, with_npi: bool, limit: int = 0) -> str:
    return RECORDS_SQL.format(
        since=sql_literal(since),
        fraud_only="true" if fraud_only else "false",
        npi_null="not null" if with_npi else "null",
        order="md5(exclusion_id)" if with_npi else "excl_date desc, exclusion_id",
        limit=f"limit {int(limit)}" if limit else "",
    )


def default_since(cur: Any, dev_years: list[int]) -> str:
    """1 January after the earliest billing year loaded: the first label window's start."""
    cur.execute("select min(data_year) from MPR.CLEAN.PROVIDER_YEAR")
    row = cur.fetchone()
    first = int(row[0]) if row and row[0] is not None else min(dev_years)
    return f"{first + 1}-01-01"


def _fetch_dicts(cur: Any, sql: str) -> list[dict[str, Any]]:
    cur.execute(sql)
    names = [d[0].lower() for d in cur.description]
    return [dict(zip(names, row, strict=True)) for row in cur.fetchall()]


def _to_record(row: dict[str, Any]) -> LeieRecord:
    return LeieRecord(
        exclusion_id=row["exclusion_id"],
        last_name=row["last_name"],
        first_name=row["first_name"],
        middle_name=row["middle_name"],
        state=row["state"],
        city=row["city"],
        general_category=row["general_category"],
        specialty=row["specialty"],
    )


def run_matching(
    rows: list[dict[str, Any]],
    registry: NpiRegistryClient,
    log: Callable[[str], None],
    label: str,
) -> tuple[list[MatchResult], bool]:
    """Match every row; returns (results, stopped_early). Stops cleanly at the API budget."""
    results: list[MatchResult] = []
    started = time.monotonic()
    for i, row in enumerate(rows, start=1):
        try:
            results.append(match_record(_to_record(row), registry))
        except BudgetExhausted as e:
            log(f"{label}: {e}; {len(results)} of {len(rows)} matched")
            return results, True
        if i % 250 == 0 or i == len(rows):
            elapsed = time.monotonic() - started
            eta = elapsed / i * (len(rows) - i)
            log(
                f"{label}: {i}/{len(rows)} ({registry.api_calls} API calls, "
                f"{registry.cache_hits} cached, {elapsed / 60:.1f} min, ~{eta / 60:.0f} min left)"
            )
    return results, False


def _summary(results: list[MatchResult]) -> list[dict[str, Any]]:
    counts = Counter(r.confidence for r in results)
    total = len(results) or 1
    return [
        {"confidence": level, "exclusions": counts[level], "share": f"{counts[level] / total:.1%}"}
        for level in LEVELS
    ]


def run_impostor(
    rows: list[dict[str, Any]], registry: Registry, log: Callable[[str], None]
) -> dict[str, MatchResult]:
    """Re-match each validation record with its true NPI hidden (see the module docstring)."""
    out: dict[str, MatchResult] = {}
    for row in rows:
        out[row["exclusion_id"]] = match_record(
            _to_record(row), HiddenNpiView(registry, row["npi"])
        )
    counts = Counter(r.confidence for r in out.values())
    log(f"impostor test: {dict(counts)} of {len(rows)} (any match is a wrong person)")
    return out


def _validation_rows(
    rows: list[dict[str, Any]],
    results: list[MatchResult],
    impostor: dict[str, MatchResult],
    stamp: dict[str, Any],
) -> list[dict[str, Any]]:
    out = []
    by_id = {r["exclusion_id"]: r for r in rows}
    for res in results:
        src = by_id[res.exclusion_id]
        imp = impostor.get(res.exclusion_id)
        row = {k: v for k, v in res.to_row().items() if k != "candidates_json"}
        row.update(stamp)
        row.update(
            {
                "true_npi": src["npi"],
                "correct": res.matched_npi == src["npi"] if res.matched_npi else None,
                "true_npi_returned": any(c.npi == src["npi"] for c in res.candidates),
                "excl_type": src["excl_type"],
                "excl_date": src["excl_date"],
                "general_category": src["general_category"],
                "specialty": src["specialty"],
                "impostor_confidence": imp.confidence if imp else None,
                "impostor_npi": imp.matched_npi if imp else None,
                "impostor_reason": imp.reason if imp else None,
            }
        )
        out.append(row)
    return out


def _validation_summary(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    table = []
    total = len(rows) or 1
    for level in LEVELS:
        subset = [r for r in rows if r["confidence"] == level]
        correct = sum(1 for r in subset if r["correct"])
        impostors = sum(1 for r in rows if r["impostor_confidence"] == level)
        table.append(
            {
                "confidence": level,
                "person_in_registry": len(subset),
                "correct_npi": correct,
                "precision": f"{correct / len(subset):.1%}" if subset and level != NONE else "",
                "person_hidden_wrong_match": impostors if level != NONE else "",
                "false_match_rate": f"{impostors / total:.1%}" if level != NONE else "",
            }
        )
    return table


@dg.asset(
    group_name="clean",
    kinds={"python", "snowflake", "s3"},
    deps=[dg.AssetKey(["CLEAN", "leie_exclusions"])],  # the dbt model (key = schema/name)
    description=(
        "LEIE -> NPI matching through the NPI Registry API for exclusions without an LEIE NPI, "
        "with a confidence level and a validation run on exclusions whose NPI is known. "
        "Writes CLEAN.LEIE_NPI_MATCH_RESULTS, OPS.NPI_MATCH_VALIDATION and the API cache."
    ),
)
def npi_matching(
    context: dg.AssetExecutionContext,
    config: NpiMatchingConfig,
    storage: StorageResource,
    snowflake: SnowflakeResource,
) -> dg.MaterializeResult:
    settings = get_settings()
    tag = f"mpr:{context.run_id}:npi_matching"

    with snowflake.get_connection() as conn:
        cur = conn.cursor()
        cur.execute(f"ALTER SESSION SET QUERY_TAG = {sql_literal(tag)}")
        since = config.excluded_since or default_since(cur, settings.dev_year_list)
        rows = _fetch_dicts(cur, _records_sql(since, config.fraud_related_only, with_npi=False))
        val_rows = (
            _fetch_dicts(
                cur,
                _records_sql(
                    since,
                    config.fraud_related_only,
                    with_npi=True,
                    limit=config.validation_sample,
                ),
            )
            if config.validation_sample
            else []
        )
        write_rows(cur, CACHE_TABLE, CACHE_COLUMNS, [])  # create if missing
        cur.execute(LOAD_CACHE_SQL)
        preloaded = {key: json.loads(resp) for key, resp in cur.fetchall()}
    context.log.info(
        f"In scope since {since}: {len(rows)} exclusions without an NPI, "
        f"{len(val_rows)} validation records; {len(preloaded)} cached responses"
    )

    def flush_rows(batch: list[dict[str, Any]]) -> None:
        with snowflake.get_connection() as c:
            write_rows(c.cursor(), CACHE_TABLE, CACHE_COLUMNS, batch)

    cache = LakeSnowflakeCache(
        storage.get(),
        preloaded,
        run_id=context.run_id,
        flush_rows=flush_rows,
        batch_size=CACHE_FLUSH_BATCH,
    )
    started = time.monotonic()
    val_results: list[MatchResult] = []
    impostor: dict[str, MatchResult] = {}
    try:
        with http.make_client(settings) as client:
            registry = NpiRegistryClient(
                client, cache, qps=settings.npi_api_qps, max_api_calls=config.max_api_calls
            )
            results, stopped = run_matching(rows, registry, context.log.info, "matching")
            if not stopped and val_rows:
                val_results, stopped = run_matching(
                    val_rows, registry, context.log.info, "validation"
                )
            if not stopped and val_rows:
                try:
                    impostor = run_impostor(val_rows, registry, context.log.info)
                except BudgetExhausted as e:
                    context.log.info(f"impostor test skipped: {e}")
                    stopped = True
    finally:
        cache.flush()
    minutes = (time.monotonic() - started) / 60

    stamp = {"matched_at": datetime.now(UTC), "run_id": context.run_id}
    result_rows = [{**r.to_row(), **stamp} for r in results]
    validation_rows = _validation_rows(val_rows, val_results, impostor, stamp)
    with snowflake.get_connection() as conn:
        cur = conn.cursor()
        cur.execute(f"ALTER SESSION SET QUERY_TAG = {sql_literal(tag)}")
        replace_table(cur, RESULTS_TABLE, RESULT_COLUMNS, result_rows)
        if val_results:
            replace_table(cur, VALIDATION_TABLE, VALIDATION_COLUMNS, validation_rows)

    summary = _summary(results)
    validation = _validation_summary(validation_rows)
    context.log.info(f"Match rates:\n{markdown_table(summary)}")
    if validation_rows:
        context.log.info(f"Validation:\n{markdown_table(validation)}")
    return dg.MaterializeResult(
        metadata={
            "excluded_since": since,
            "fraud_related_only": config.fraud_related_only,
            "in_scope": len(rows),
            "matched": len(results),
            "stopped_at_budget": stopped,
            "api_calls": registry.api_calls,
            "api_errors": registry.api_errors,
            "cache_hits": registry.cache_hits,
            "lake_cache_hits": cache.lake_hits,
            "minutes": round(minutes, 1),
            "match_rates": dg.MetadataValue.md(markdown_table(summary)),
            "validation": dg.MetadataValue.md(markdown_table(validation)),
        }
    )
