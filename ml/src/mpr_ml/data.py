"""Training and evaluation data from Snowflake.

- Training set: built in SQL inside Snowflake (brief): every positive plus a deterministic hash
  sample of negatives (`neg_rate`, default 10%), each negative weighted 1/neg_rate so the weighted
  data matches the real population. Saved as MPR.ML.TRAINING_SET for audit, then pulled.
- Validation and test years: pulled in FULL (never downsampled); metrics need the real base rate.

Only provider-years with in_training_eval are used (no prior exclusion, no uncertain match, no
non-fraud-only window, complete label window). Pulls are cached under data/ml_cache/ (git-ignored)
keyed by the SQL and the feature tables' last change, so reruns skip the transfer.
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import snowflake.connector

from mpr_common.settings import get_settings, materialize_private_key
from mpr_ml.feature_text import load_catalog

CATEGORICAL = ["specialty", "specialty_group", "state", "state_kind", "ruca_class"]
CACHE_DIR = Path(os.environ.get("MPR_ML_CACHE", "data/ml_cache"))
TRAINING_TABLE = "MPR.ML.TRAINING_SET"


@dataclass(frozen=True)
class Split:
    """Which years train, validate and test, for one label window."""

    train_years: tuple[int, ...]
    valid_year: int
    test_year: int
    label_window: int = 2
    neg_rate: float = 0.10
    name: str = "dev"

    @property
    def label_col(self) -> str:
        return "label" if self.label_window == 2 else f"label_{self.label_window}y"

    @property
    def eval_col(self) -> str:
        return (
            "in_training_eval"
            if self.label_window == 2
            else f"in_training_eval_{self.label_window}y"
        )


@dataclass
class FeatureSet:
    numeric: list[str]
    categorical: list[str] = field(default_factory=lambda: list(CATEGORICAL))

    @property
    def all(self) -> list[str]:
        return self.numeric + self.categorical


def feature_set() -> FeatureSet:
    catalog = load_catalog()
    numeric = [f for f, spec in catalog.items() if spec.format != "text"]
    return FeatureSet(numeric=numeric)


def connect() -> Any:
    materialize_private_key()
    s = get_settings()
    return snowflake.connector.connect(
        account=s.snowflake_account,
        user=s.snowflake_pipeline_user,
        private_key_file=s.snowflake_pipeline_private_key_path,
        private_key_file_pwd=s.snowflake_pipeline_private_key_passphrase or None,
        role=s.snowflake_pipeline_role,
        warehouse=s.snowflake_pipeline_warehouse,
        database=s.snowflake_database,
        session_parameters={"QUERY_TAG": "mpr:ml"},
    )


def _select(split: Split, features: FeatureSet) -> str:
    cols = ", ".join(f"f.{c}" for c in features.all)
    return (
        f"select f.npi, f.data_year, {cols}, l.{split.label_col} as label "
        "from MPR.FEATURES.PROVIDER_YEAR_FEATURES f "
        "join MPR.FEATURES.PROVIDER_YEAR_LABELS l using (npi, data_year) "
        f"where l.{split.eval_col}"
    )


def training_set_sql(split: Split, features: FeatureSet) -> str:
    years = ", ".join(str(y) for y in split.train_years)
    threshold = int(round(split.neg_rate * 1_000_000))
    weight = 1.0 / split.neg_rate
    return (
        f"create or replace table {TRAINING_TABLE} as "
        f"select t.*, case when t.label = 1 then 1.0 else {weight} end as weight "
        f"from ({_select(split, features)} and f.data_year in ({years})) t "
        f"where t.label = 1 or mod(abs(hash(t.npi, t.data_year)), 1000000) < {threshold}"
    )


def eval_year_sql(split: Split, features: FeatureSet, year: int) -> str:
    return f"{_select(split, features)} and f.data_year = {year}"


def fetch_scoring_frame(cur: Any, features: FeatureSet, year: int) -> pd.DataFrame:
    """One data year, ready to score, with little memory: numerics become float32 in Arrow,
    before pandas sees them (a year is ~1.3 M rows x 94 columns; float64 pandas plus a
    prepare() copy peaked at ~3.7 GB, this stays near 1 GB)."""
    import pyarrow as pa
    import pyarrow.compute as pc

    cur.execute(scoring_sql(features, year))
    table = cur.fetch_arrow_all()
    if table is None:  # no rows
        return pd.DataFrame(columns=["npi", "data_year", *features.all])
    table = table.rename_columns([c.lower() for c in table.column_names])
    numeric = set(features.numeric)
    for i, name in enumerate(table.column_names):
        if name in numeric:
            table = table.set_column(i, name, pc.cast(table.column(i), pa.float32()))
    df = table.to_pandas(self_destruct=True)
    del table
    for c in features.categorical:
        df[c] = df[c].astype("category")
    return df


def scoring_sql(features: FeatureSet, year: int) -> str:
    """Every provider-year of one data year: scoring has no label filter and no sampling."""
    cols = ", ".join(f"f.{c}" for c in features.all)
    return (
        f"select f.npi, f.data_year, {cols} "
        f"from MPR.FEATURES.PROVIDER_YEAR_FEATURES f where f.data_year = {int(year)}"
    )


def _tables_version(cur: Any) -> str:
    cur.execute(
        "select listagg(table_name || ':' || last_altered::varchar, ',') "
        "within group (order by table_name) from MPR.INFORMATION_SCHEMA.TABLES "
        "where table_schema = 'FEATURES'"
    )
    row = cur.fetchone()
    return str(row[0]) if row else ""


def _fetch(cur: Any, sql: str, version: str, refresh: bool) -> pd.DataFrame:
    key = hashlib.sha1(f"{version}|{sql}".encode()).hexdigest()[:16]
    path = CACHE_DIR / f"{key}.parquet"
    if path.exists() and not refresh:
        return pd.read_parquet(path)
    cur.execute(sql)
    df = cur.fetch_pandas_all()
    df.columns = [c.lower() for c in df.columns]
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    df.to_parquet(path)
    return df


def prepare(df: pd.DataFrame, features: FeatureSet) -> pd.DataFrame:
    """Numeric features as float32 (booleans 0/1), categoricals as pandas category."""
    out = df.copy()
    for c in features.numeric:
        out[c] = pd.to_numeric(out[c].astype("float64"), errors="coerce").astype(np.float32)
    for c in features.categorical:
        out[c] = out[c].astype("category")
    if "label" in out:  # scoring frames have no label
        out["label"] = out["label"].astype(np.int8)
    if "weight" in out:
        out["weight"] = out["weight"].astype(np.float64)
    return out


def align_categories(frames: list[pd.DataFrame], features: FeatureSet) -> None:
    """Use the training frame's categories everywhere; unseen values become missing."""
    train = frames[0]
    for c in features.categorical:
        cats = train[c].cat.categories
        for f in frames[1:]:
            f[c] = pd.Categorical(f[c].astype("object"), categories=cats)


def load(
    split: Split, *, refresh: bool = False
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, FeatureSet]:
    features = feature_set()
    conn = connect()
    try:
        cur = conn.cursor()
        version = _tables_version(cur)
        build = training_set_sql(split, features)
        cur.execute(build)  # rebuilt every run, so ML.TRAINING_SET always matches the last run
        train = _fetch(cur, f"select * from {TRAINING_TABLE}", version + build, refresh)
        valid = _fetch(cur, eval_year_sql(split, features, split.valid_year), version, refresh)
        test = _fetch(cur, eval_year_sql(split, features, split.test_year), version, refresh)
    finally:
        conn.close()
    frames = [prepare(train, features), prepare(valid, features), prepare(test, features)]
    align_categories(frames, features)
    return frames[0], frames[1], frames[2], features
