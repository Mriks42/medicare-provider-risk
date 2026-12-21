"""The serving tables: what the pipeline exports and the app reads (Postgres schema `serving`).

Each table is built in Snowflake (dbt models in dbt/models/serving, schema SERVING), exported as
Parquet to s3://<lake>/serving/<export_id>/<table>.parquet, then loaded into Postgres. Column
types come from the data; this module adds what the data can't say: keys, indexes and which text
columns hold JSON. The API (M6) imports the same names.
"""

from __future__ import annotations

from dataclasses import dataclass, field

POSTGRES_SCHEMA = "serving"


@dataclass(frozen=True)
class TableSpec:
    name: str
    description: str
    primary_key: tuple[str, ...] = ()
    indexes: tuple[tuple[str, ...], ...] = ()
    json_columns: tuple[str, ...] = ()
    # (column, dimensions): JSON-text vectors in the Parquet become pgvector columns with an
    # HNSW cosine index (guidance passages, M7).
    vector_columns: tuple[tuple[str, int], ...] = ()
    # Text columns searched with ILIKE '%term%': a trigram (pg_trgm) GIN index makes that fast.
    trgm_columns: tuple[str, ...] = ()
    # Extra column definitions are never needed: types follow the exported Parquet schema.
    notes: str = field(default="", compare=False)


SERVING_TABLES: dict[str, TableSpec] = {
    t.name: t
    for t in [
        TableSpec(
            "provider_risk",
            "The risk list: one row per provider in the latest scored year, from the latest "
            "scoring run, with tier, rank, percentile and the top reasons.",
            primary_key=("npi",),
            indexes=(("rank",), ("tier", "rank"), ("state", "rank"), ("specialty", "rank")),
            json_columns=("reasons",),
            trgm_columns=("display_name",),
        ),
        TableSpec(
            "provider_scores",
            "Risk history: every provider-year of the latest complete run of each model version.",
            primary_key=("score_run_id", "npi", "data_year"),
            indexes=(("npi",),),
        ),
        TableSpec(
            "provider_years",
            "Billing history per provider-year with peer comparisons, for scored providers.",
            primary_key=("npi", "data_year"),
            indexes=(("data_year", "specialty", "state"),),
        ),
        TableSpec(
            "peer_groups",
            "Distribution of the main billing measures per specialty and state (latest year).",
            primary_key=("data_year", "specialty", "state"),
        ),
        TableSpec(
            "model_info",
            "Registered models used for scoring: split, test-year metrics and fairness.",
            primary_key=("model_version",),
            json_columns=("report",),
        ),
        TableSpec(
            "data_freshness",
            "Latest state of each data source: release, age, coverage and status.",
            primary_key=("source",),
        ),
        TableSpec(
            "pipeline_runs",
            "Pipeline runs with status, duration and Snowflake credits.",
            primary_key=("run_key",),
        ),
        TableSpec(
            "dbt_results",
            "dbt test results from the latest dbt invocation of each run.",
            indexes=(("run_key",),),
        ),
        TableSpec(
            "live_check",
            "Live check: for each monthly LEIE file, where the model ranked the providers it "
            "newly excluded for fraud.",
            primary_key=("leie_month", "check_kind", "model_version"),
        ),
        TableSpec(
            "live_check_providers",
            "Live check detail, one row per newly excluded provider.",
            indexes=(("leie_month",), ("npi",)),
        ),
        TableSpec(
            "feature_drift",
            "Feature drift (PSI) of the latest scored year against the year before.",
            indexes=(("feature",),),
        ),
        TableSpec(
            "guidance_docs",
            "OIG guidance documents for the briefs' citations: title, collection, link, date.",
            primary_key=("doc_id",),
        ),
        TableSpec(
            "guidance_chunks",
            "Guidance passages with embeddings (pgvector) for retrieval.",
            primary_key=("chunk_id",),
            indexes=(("doc_id",),),
            vector_columns=(("embedding", 384),),
        ),
    ]
}
