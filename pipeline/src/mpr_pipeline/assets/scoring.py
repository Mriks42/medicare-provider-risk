"""Dagster multi-asset `provider_scoring`: batch scoring with the champion model, plus feature drift.

Scores every provider-year of every data year AFTER the champion's last training year (for the
M4 champion: 2022 = its validation year, 2023 = its test year, 2024 = the official risk list).
Years the model trained on are never scored: those scores would look better than they are.

A scoring run is skipped when nothing it depends on changed since the last complete run: same
model version, same billing inputs (Snowflake HASH_AGG of CLEAN.PROVIDER_YEAR for the scored years
and the year before), same feature code (dbt SQL, macros, catalog), same scoring code. Monthly LEIE
updates change labels, not features, so most monthly runs reuse the existing scores. (Hashing the
feature table itself doesn't work: each dbt rebuild changes some float values in the last bit.)

Memory: one year is fetched as Arrow with float32 numerics and freed before the next one, so a
run peaks around 3-4 GB (the Fargate task has 8 GB). A killed run leaves score rows without a
SCORE_RUNS row; the next run deletes them.

Assets (one per table, so dbt can depend on each):
  provider_scores  MPR.ML.SCORES       one row per (score_run_id, npi, data_year); appended
  score_runs       MPR.ML.SCORE_RUNS   one row per scoring run (complete or failed)
  scoring_models   MPR.ML.MODELS       the registered model behind the scores, with its report
  feature_drift    MPR.OPS.FEATURE_DRIFT  PSI per feature, latest scored year vs the year before
"""

import gc
import json
import time
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import dagster as dg
import pandas as pd
import pyarrow as pa
from dagster_dbt import get_asset_key_for_model
from dagster_snowflake import SnowflakeResource
from pydantic import Field

from mpr_common.settings import get_settings
from mpr_ml.data import FeatureSet, feature_set, fetch_scoring_frame
from mpr_ml.feature_text import load_catalog
from mpr_ml.registry import Champion, load_champion
from mpr_ml.scoring import (
    SCORING_VERSION,
    drift_level,
    feature_drift,
    files_hash,
    fingerprint,
    psi,
    score_year,
    scoring_years,
)
from mpr_pipeline.assets.dbt import DBT_PROJECT_DIR, mpr_dbt_assets
from mpr_pipeline.assets.loading import markdown_table
from mpr_pipeline.ops_tables import (
    DRIFT_COLUMNS,
    DRIFT_TABLE,
    FEATURES_TABLE,
    MODELS_COLUMNS,
    MODELS_TABLE,
    SCORE_RUNS_COLUMNS,
    SCORE_RUNS_TABLE,
    SCORES_COLUMNS,
    SCORES_TABLE,
    create_table_sql,
)
from mpr_pipeline.snowflake_load import sql_literal
from mpr_pipeline.snowflake_write import write_arrow, write_rows

FEATURES_KEY = get_asset_key_for_model([mpr_dbt_assets], "provider_year_features")
SCORING_KEYS = ("provider_scores", "score_runs", "scoring_models", "feature_drift")


class ScoringConfig(dg.Config):
    years: list[int] = Field(
        default_factory=list,
        description="Data years to score. Empty: every year after the champion's last training year.",
    )
    force: bool = Field(
        default=False,
        description="Score even if the model and the features are unchanged since the last run.",
    )


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _record_model(cur: Any, champion: Champion, features: FeatureSet) -> None:
    cur.execute(create_table_sql(MODELS_TABLE, MODELS_COLUMNS))
    cur.execute(
        f"DELETE FROM {MODELS_TABLE} WHERE MODEL_NAME = %s AND MODEL_VERSION = %s",
        (champion.name, champion.version),
    )
    write_rows(
        cur,
        MODELS_TABLE,
        MODELS_COLUMNS,
        [
            {
                "model_name": champion.name,
                "model_version": champion.version,
                "alias": champion.alias,
                "model_run_id": champion.run_id,
                "train_years": json.dumps(champion.train_years),
                "valid_year": champion.valid_year,
                "test_year": champion.test_year,
                "label_window": champion.label_window,
                "n_features": len(features.all),
                "report": json.dumps(champion.report, default=str, allow_nan=False),
                "recorded_at": _now(),
            }
        ],
    )


# The code that turns billing rows into features and reasons (scoring re-runs when it changes).
FEATURE_CODE = [
    DBT_PROJECT_DIR / "models" / "features" / "provider_year_features.sql",
    DBT_PROJECT_DIR / "macros" / "features.sql",
    DBT_PROJECT_DIR / "macros" / "portable.sql",
    DBT_PROJECT_DIR / "seeds" / "feature_catalog.csv",
    DBT_PROJECT_DIR / "dbt_project.yml",
]
INPUTS_TABLE = "MPR.CLEAN.PROVIDER_YEAR"
ORPHAN_AGE_HOURS = 6


def _run_row(
    score_run_id: str,
    run_key: str,
    champion: Champion,
    years: list[int],
    rows: int,
    print_: str,
    status: str,
    started_at: str,
    seconds: float,
    details: dict[str, Any],
) -> dict[str, Any]:
    return {
        "score_run_id": score_run_id,
        "run_key": run_key,
        "model_name": champion.name,
        "model_version": champion.version,
        "model_run_id": champion.run_id,
        "years": json.dumps(years),
        "rows_scored": rows,
        "fingerprint": print_,
        "scoring_version": SCORING_VERSION,
        "status": status,
        "started_at": started_at,
        "finished_at": _now(),
        "seconds": seconds,
        "details": json.dumps(details, default=str),
    }


@dg.multi_asset(
    name="provider_scoring",
    specs=[
        dg.AssetSpec(
            "provider_scores",
            group_name="scoring",
            kinds={"python", "lightgbm", "snowflake"},
            deps=[FEATURES_KEY],
            description=(
                "ML.SCORES: every provider-year after the champion's training years scored with "
                "mpr-fraud-risk@champion: score, rank, percentile, tier and the top 3 "
                "plain-English reasons. Appended per scoring run; skipped when nothing changed."
            ),
        ),
        dg.AssetSpec(
            "score_runs",
            group_name="scoring",
            kinds={"snowflake"},
            deps=[FEATURES_KEY],
            description="ML.SCORE_RUNS: one row per scoring run (complete or failed).",
        ),
        dg.AssetSpec(
            "scoring_models",
            group_name="scoring",
            kinds={"snowflake"},
            description="ML.MODELS: the registered model behind the scores, with its report.",
        ),
        dg.AssetSpec(
            "feature_drift",
            group_name="scoring",
            kinds={"snowflake"},
            deps=[FEATURES_KEY],
            description="OPS.FEATURE_DRIFT: PSI per feature, latest scored year vs the year before.",
        ),
    ],
)
def provider_scoring(
    context: dg.AssetExecutionContext, config: ScoringConfig, snowflake: SnowflakeResource
) -> Iterator[dg.MaterializeResult]:
    metadata = _score(context, config, snowflake)
    yield dg.MaterializeResult(asset_key="provider_scores", metadata=metadata)
    for key in SCORING_KEYS[1:]:
        yield dg.MaterializeResult(asset_key=key)


def _score(
    context: dg.AssetExecutionContext, config: ScoringConfig, snowflake: SnowflakeResource
) -> dict[str, Any]:
    started = time.monotonic()
    started_at = _now()
    champion = load_champion(get_settings())
    features = feature_set()
    catalog = load_catalog()
    context.log.info(
        f"champion: {champion.name} version {champion.version} (run {champion.run_id}), "
        f"trained on {champion.train_years[0]}-{champion.last_train_year}"
    )
    score_run_id = uuid.uuid4().hex
    with snowflake.get_connection() as conn:
        cur = conn.cursor()
        tag = f"mpr:{context.run_id}:provider_scoring"
        cur.execute(f"ALTER SESSION SET QUERY_TAG = {sql_literal(tag)}")
        for table, columns in (
            (SCORES_TABLE, SCORES_COLUMNS),
            (SCORE_RUNS_TABLE, SCORE_RUNS_COLUMNS),
            (DRIFT_TABLE, DRIFT_COLUMNS),
        ):
            cur.execute(create_table_sql(table, columns))

        cur.execute(f"SELECT DISTINCT DATA_YEAR FROM {FEATURES_TABLE} ORDER BY 1")
        available = [int(r[0]) for r in cur.fetchall()]
        try:
            years = scoring_years(available, champion.train_years, config.years)
        except ValueError as e:
            raise dg.Failure(str(e)) from e
        if not years:
            raise dg.Failure(f"no feature years after {champion.last_train_year} to score")
        # rows of runs that were killed before they could clean up after themselves
        cur.execute(
            f"DELETE FROM {SCORES_TABLE} WHERE SCORE_RUN_ID NOT IN "
            f"(SELECT SCORE_RUN_ID FROM {SCORE_RUNS_TABLE}) "
            f"AND SCORED_AT < DATEADD('hour', -{ORPHAN_AGE_HOURS}, CURRENT_TIMESTAMP())"
        )
        if cur.rowcount:
            context.log.info(f"removed {cur.rowcount:,} score rows of unfinished runs")
        # features of year t use billing years t and t-1
        cur.execute(
            f"SELECT DATA_YEAR, COUNT(*), HASH_AGG(*) FROM {INPUTS_TABLE} "
            f"WHERE DATA_YEAR BETWEEN {min(years) - 1} AND {max(years)} GROUP BY 1 ORDER BY 1"
        )
        model_ids = [champion.name, champion.version, champion.run_id]
        print_ = fingerprint(
            model_ids, years, [tuple(r) for r in cur.fetchall()], files_hash(FEATURE_CODE)
        )
        cur.execute(
            f"SELECT SCORE_RUN_ID, FINGERPRINT FROM {SCORE_RUNS_TABLE} "
            "WHERE STATUS = 'complete' ORDER BY FINISHED_AT DESC LIMIT 1"
        )
        last = cur.fetchone()
        _record_model(cur, champion, features)

        if last and last[1] == print_ and not config.force:
            context.log.info(f"model and inputs unchanged since scoring run {last[0]}: skipped")
            return {
                "skipped": True,
                "reused_score_run_id": last[0],
                "model_version": champion.version,
                "years": years,
            }

        summary: list[dict[str, Any]] = []
        frames: dict[int, pd.DataFrame] = {}
        scores_by_year: dict[int, Any] = {}
        details: dict[str, Any] = {"years": {}}
        scored_at = _now()
        total = 0
        try:
            for year in years:
                t = time.monotonic()
                df = fetch_scoring_frame(cur, features, year)
                fetch_s = time.monotonic() - t
                scored = score_year(champion.model, df, features, catalog, data_year=year)
                out = scored.frame
                out.insert(0, "score_run_id", score_run_id)
                out["model_name"] = champion.name
                out["model_version"] = champion.version
                out["scored_at"] = scored_at
                total += write_arrow(
                    cur,
                    SCORES_TABLE,
                    SCORES_COLUMNS,
                    pa.Table.from_pandas(out[list(SCORES_COLUMNS)], preserve_index=False),
                )
                row = {
                    "year": year,
                    "rows": len(out),
                    "distinct_scores": scored.distinct_scores,
                    **{f"tier_{k}": v for k, v in scored.tier_counts.items()},
                    "min_high_score": round(scored.min_score_high, 6),
                    "fetch_s": round(fetch_s, 1),
                    "seconds": round(time.monotonic() - t, 1),
                }
                summary.append(row)
                details["years"][str(year)] = {**row, "cutoffs": scored.cutoffs}
                context.log.info(f"scored {year}: {row}")
                frames[year] = df[features.numeric].copy()
                scores_by_year[year] = out["score"].to_numpy()
                for old in [y for y in frames if y < year - 1]:  # keep what drift needs
                    del frames[old], scores_by_year[old]
                del df, scored, out  # free this year before fetching the next
                gc.collect()
        except Exception:
            cur.execute(f"DELETE FROM {SCORES_TABLE} WHERE SCORE_RUN_ID = %s", (score_run_id,))
            write_rows(
                cur,
                SCORE_RUNS_TABLE,
                SCORE_RUNS_COLUMNS,
                [
                    _run_row(
                        score_run_id,
                        context.run_id,
                        champion,
                        years,
                        0,
                        print_,
                        "failed",
                        started_at,
                        round(time.monotonic() - started, 1),
                        details,
                    )
                ],
            )
            raise

        drift_rows: list[dict[str, Any]] = []
        if len(years) >= 2 and years[-2] in frames:
            ref_year, cur_year = years[-2], years[-1]
            labels = {name: spec.label for name, spec in catalog.items()}
            drift_rows = feature_drift(frames[ref_year], frames[cur_year], features.numeric, labels)
            score_psi = psi(scores_by_year[ref_year], scores_by_year[cur_year])
            drift_rows.insert(
                0,
                {
                    "feature": "model_score",
                    "label": "Model score",
                    "psi": round(score_psi, 5),
                    "level": drift_level(score_psi),
                },
            )
            computed_at = _now()
            for r in drift_rows:
                r.update(
                    score_run_id=score_run_id,
                    run_key=context.run_id,
                    ref_year=ref_year,
                    cur_year=cur_year,
                    computed_at=computed_at,
                )
            write_rows(cur, DRIFT_TABLE, DRIFT_COLUMNS, drift_rows)
            details["drift"] = {
                "ref_year": ref_year,
                "cur_year": cur_year,
                "major": [r["feature"] for r in drift_rows if r["level"] == "major"],
                "moderate": [r["feature"] for r in drift_rows if r["level"] == "moderate"],
            }

        seconds = round(time.monotonic() - started, 1)
        write_rows(
            cur,
            SCORE_RUNS_TABLE,
            SCORE_RUNS_COLUMNS,
            [
                _run_row(
                    score_run_id,
                    context.run_id,
                    champion,
                    years,
                    total,
                    print_,
                    "complete",
                    started_at,
                    seconds,
                    details,
                )
            ],
        )

    top_drift = [
        {"feature": r["feature"], "psi": r["psi"], "level": r["level"]} for r in drift_rows[:8]
    ]
    return {
        "score_run_id": score_run_id,
        "model_version": champion.version,
        "rows": total,
        "seconds": seconds,
        "years": dg.MetadataValue.md(markdown_table(summary)),
        "drift_top": dg.MetadataValue.md(markdown_table(top_drift)),
    }
