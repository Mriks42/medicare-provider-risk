"""The MLflow model registry, reachable from the laptop and from the Fargate task.

MLflow tracking is a SQLite file. Training runs on the laptop and writes mlruns/mlflow.db; the
copy at s3://<lake>/mlflow/tracking/mlflow.db is what the pipeline task reads (the lake bucket is
versioned, so an overwrite is recoverable for 90 days). Model artifacts already live in S3.

    uv run python -m mpr_ml.registry show            # champion, versions, where the DB copies are
    uv run python -m mpr_ml.registry push            # upload mlruns/mlflow.db to the lake
    uv run python -m mpr_ml.registry promote 3       # move the champion alias to version 3, push

Only one writer exists (the laptop), so there is no locking. Promotion is a human decision: a
retrained model is registered as a new version and becomes the champion only after review.
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from mpr_common.settings import Settings, get_settings
from mpr_common.storage import Storage, build_storage

log = logging.getLogger(__name__)

MODEL_NAME = "mpr-fraud-risk"
CHAMPION_ALIAS = "champion"
TRACKING_KEY = "mlflow/tracking/mlflow.db"


@dataclass
class Champion:
    name: str
    version: str
    alias: str
    run_id: str
    model: Any
    train_years: list[int]
    valid_year: int
    test_year: int
    label_window: int
    report: dict[str, Any]

    @property
    def last_train_year(self) -> int:
        return max(self.train_years)


def _quiet_mlflow() -> None:
    os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
    os.environ.setdefault("MLFLOW_ENABLE_ARTIFACTS_PROGRESS_BAR", "false")


def tracking_uri(path: str | Path) -> str:
    return f"sqlite:///{Path(path).resolve()}"


def ensure_tracking_db(settings: Settings, store: Storage | None = None) -> Path:
    """Local path of the tracking DB, downloading the lake copy if there is no local file."""
    path = Path(settings.mlflow_tracking_db)
    if path.exists():
        return path
    store = store or build_storage(settings)
    if not store.exists(TRACKING_KEY):
        raise FileNotFoundError(
            f"No MLflow tracking DB at {path} or {store.uri(TRACKING_KEY)}. "
            "Train a model and run `python -m mpr_ml.registry push` first."
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(store.read_bytes(TRACKING_KEY))
    log.info("MLflow tracking DB downloaded from %s", store.uri(TRACKING_KEY))
    return path


def push_tracking_db(settings: Settings, store: Storage | None = None) -> str:
    path = Path(settings.mlflow_tracking_db)
    store = store or build_storage(settings)
    store.write_bytes(TRACKING_KEY, path.read_bytes(), "application/vnd.sqlite3")
    return store.uri(TRACKING_KEY)


def _parse_years(value: str | None) -> list[int]:
    return [int(y) for y in json.loads(value or "[]")]


def json_safe(value: Any) -> Any:
    """NaN and infinity -> None, recursively. Strict JSON (Postgres jsonb) has no NaN, and the
    M4 report has NaN recalls for groups without positives."""
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {k: json_safe(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [json_safe(v) for v in value]
    return value


def load_champion(settings: Settings, alias: str = CHAMPION_ALIAS) -> Champion:
    """The model behind `alias`, with the split it was trained on and its results report."""
    _quiet_mlflow()
    if settings.aws_profile:
        os.environ.setdefault("AWS_PROFILE", settings.aws_profile)
    import mlflow
    from mlflow import MlflowClient

    mlflow.set_tracking_uri(tracking_uri(ensure_tracking_db(settings)))
    client = MlflowClient()
    mv = client.get_model_version_by_alias(MODEL_NAME, alias)
    if not mv.run_id:
        raise ValueError(f"{MODEL_NAME}@{alias} has no MLflow run")
    run_id: str = mv.run_id
    run = client.get_run(run_id)
    params = run.data.params
    model = mlflow.lightgbm.load_model(f"models:/{MODEL_NAME}@{alias}")
    try:
        report = mlflow.artifacts.load_dict(f"runs:/{run_id}/report.json")
    except Exception:  # the report is documentation; scoring doesn't need it
        log.warning("report.json not found for run %s", run_id)
        report = {}
    return Champion(
        name=MODEL_NAME,
        version=str(mv.version),
        alias=alias,
        run_id=run_id,
        model=model,
        train_years=_parse_years(params.get("split.train_years")),
        valid_year=int(params.get("split.valid_year", 0)),
        test_year=int(params.get("split.test_year", 0)),
        label_window=int(params.get("split.label_window_years", 2)),
        report=json_safe(report),
    )


def promote(settings: Settings, version: str, alias: str = CHAMPION_ALIAS) -> None:
    _quiet_mlflow()
    import mlflow
    from mlflow import MlflowClient

    mlflow.set_tracking_uri(tracking_uri(settings.mlflow_tracking_db))
    MlflowClient().set_registered_model_alias(MODEL_NAME, alias, version)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("show")
    sub.add_parser("push")
    p = sub.add_parser("promote")
    p.add_argument("version")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = get_settings()
    if settings.aws_profile:
        os.environ.setdefault("AWS_PROFILE", settings.aws_profile)
    if args.cmd == "promote":
        promote(settings, args.version)
        print(f"{MODEL_NAME}@{CHAMPION_ALIAS} -> version {args.version}")
    if args.cmd in ("push", "promote"):
        print(f"tracking DB uploaded to {push_tracking_db(settings)}")
    if args.cmd == "show":
        _quiet_mlflow()
        import mlflow
        from mlflow import MlflowClient

        mlflow.set_tracking_uri(tracking_uri(settings.mlflow_tracking_db))
        client = MlflowClient()
        for mv in client.search_model_versions(f"name = '{MODEL_NAME}'"):
            print(f"version {mv.version}: run {mv.run_id}, aliases {mv.aliases}, tags {mv.tags}")
        store = build_storage(settings)
        print(
            f"local {settings.mlflow_tracking_db}; lake copy {store.uri(TRACKING_KEY)} "
            f"({'present' if store.exists(TRACKING_KEY) else 'missing'})"
        )


if __name__ == "__main__":
    main()
