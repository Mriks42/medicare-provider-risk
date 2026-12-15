"""Train and evaluate the four models for one split; log to MLflow; write a results report.

    uv run python -m mpr_ml.train --scope dev            # 2021 / 2022 / 2023 (M1-M3 data)
    uv run python -m mpr_ml.train --scope all            # train 2014-2021, valid 2022, test 2023
    uv run python -m mpr_ml.train --scope all --window 3 # 3-year label sensitivity check

The test year is touched once, at the end, for every model. Reports go to
docs/results/<scope>_<window>y.md (+ .json). MLflow: tracking in mlruns/mlflow.db (git-ignored),
artifacts in s3://<lake>/mlflow/. The LightGBM model is registered as "mpr-fraud-risk".
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import platform
import resource
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np

from mpr_common.settings import get_settings
from mpr_ml import data as data_mod
from mpr_ml.data import Split
from mpr_ml.explain import explain_rows, global_importance
from mpr_ml.metrics import group_report, ranking_report
from mpr_ml.models import (
    Fitted,
    baseline_scores,
    fit_isolation_forest,
    fit_lightgbm,
    fit_logistic,
)

log = logging.getLogger("mpr_ml.train")
REPORT_DIR = Path("docs/results")
MODEL_NAME = "mpr-fraud-risk"
DISCLAIMER = "Prioritization for investigators, not a fraud verdict."

SPLITS: dict[tuple[str, int], Split] = {
    ("dev", 2): Split((2021,), 2022, 2023, 2, name="dev"),
    ("all", 2): Split(tuple(range(2014, 2022)), 2022, 2023, 2, name="all"),
    ("all", 3): Split(tuple(range(2014, 2021)), 2021, 2022, 3, name="all"),
}


def peak_memory_mb() -> float:
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return rss / 1e6 if platform.system() == "Darwin" else rss / 1e3  # bytes on macOS, KB on Linux


def fmt(x: float, digits: int = 4) -> str:
    return "n/a" if x is None or (isinstance(x, float) and np.isnan(x)) else f"{x:.{digits}f}"


def pct(x: float) -> str:
    return "n/a" if x is None or (isinstance(x, float) and np.isnan(x)) else f"{x:.2%}"


def run(split: Split, *, trials: int, seed: int, refresh: bool, use_mlflow: bool) -> dict[str, Any]:
    started_at = datetime.now(UTC)
    t0 = time.perf_counter()
    train, valid, test, features = data_mod.load(split, refresh=refresh)
    load_seconds = time.perf_counter() - t0
    log.info(
        "data: train %d rows (%d positives), valid %d (%d), test %d (%d) in %.0fs",
        len(train),
        train["label"].sum(),
        len(valid),
        valid["label"].sum(),
        len(test),
        test["label"].sum(),
        load_seconds,
    )

    fitted: list[Fitted] = []
    baseline = Fitted("baseline", None)
    baseline.valid_pr_auc = float(
        ranking_report(valid["label"], baseline_scores(valid), n_boot=1).pr_auc
    )
    fitted.append(baseline)

    t = time.perf_counter()
    lr = fit_logistic(train, valid, features, cs=(0.01, 0.1, 1.0))
    lr.fit_seconds = time.perf_counter() - t
    fitted.append(lr)

    t = time.perf_counter()
    lgbm, study = fit_lightgbm(train, valid, features, n_trials=trials, seed=seed)
    lgbm.fit_seconds = time.perf_counter() - t
    fitted.append(lgbm)

    t = time.perf_counter()
    iso = fit_isolation_forest(train, valid, features, seed)
    iso.fit_seconds = time.perf_counter() - t
    fitted.append(iso)

    # Test year: once, for every model.
    results: dict[str, Any] = {}
    test_scores: dict[str, np.ndarray] = {}
    for f in fitted:
        s = f.score(test, features)
        test_scores[f.name] = s
        rep = ranking_report(test["label"], s, n_boot=500, seed=seed)
        results[f.name] = {
            "valid_pr_auc": f.valid_pr_auc,
            "test": {
                "n": rep.n,
                "positives": rep.positives,
                "base_rate": rep.base_rate,
                "pr_auc": rep.pr_auc,
                "pr_auc_ci": rep.pr_auc_ci,
                "at_k": rep.at_k,
            },
            "params": f.params,
            "fit_seconds": round(f.fit_seconds, 1),
        }

    main = test_scores["lightgbm"]
    fairness = {
        "specialty_group": group_report(test["label"], main, test["specialty_group"]),
        "ruca_class": group_report(test["label"], main, test["ruca_class"]),
        "state": group_report(test["label"], main, test["state"], min_rows=20000),
    }

    importance = global_importance(
        lgbm.model, valid.sample(min(20000, len(valid)), random_state=seed), features
    )
    top_idx = np.argsort(-np.nan_to_num(main, nan=-1))[:10]
    top_rows = test.iloc[top_idx]
    reasons = explain_rows(lgbm.model, top_rows, features)
    top_list = [
        {
            "rank": i + 1,
            "npi": str(r["npi"]),
            "specialty": str(r["specialty"]),
            "state": str(r["state"]),
            "score": float(main[top_idx[i]]),
            "label": int(r["label"]),
            "reasons": reasons[i],
        }
        for i, (_, r) in enumerate(top_rows.iterrows())
    ]

    report = {
        "split": {
            "name": split.name,
            "label_window_years": split.label_window,
            "train_years": list(split.train_years),
            "valid_year": split.valid_year,
            "test_year": split.test_year,
            "neg_rate": split.neg_rate,
        },
        "data": {
            "train_rows": len(train),
            "train_positives": int(train["label"].sum()),
            "valid_rows": len(valid),
            "valid_positives": int(valid["label"].sum()),
            "test_rows": len(test),
            "test_positives": int(test["label"].sum()),
            "features": len(features.all),
        },
        "results": results,
        "fairness": fairness,
        "importance": importance,
        "top_list": top_list,
        "optuna_trials": trials,
        "timing": {
            "load_seconds": round(load_seconds, 1),
            "total_seconds": round(time.perf_counter() - t0, 1),
            "peak_memory_mb": round(peak_memory_mb()),
        },
        "started_at": started_at.isoformat(),
        "finished_at": datetime.now(UTC).isoformat(),
        "disclaimer": DISCLAIMER,
    }
    if use_mlflow:
        try:
            report["mlflow"] = log_mlflow(split, report, lgbm, study)
        except Exception as e:  # keep the results even if tracking fails
            log.exception("MLflow logging failed")
            report["mlflow_error"] = f"{type(e).__name__}: {e}"
    return report


def log_mlflow(split: Split, report: dict[str, Any], lgbm: Fitted, study: Any) -> dict[str, Any]:
    os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
    import mlflow

    s = get_settings()
    if s.aws_profile:
        os.environ.setdefault("AWS_PROFILE", s.aws_profile)
    Path("mlruns").mkdir(exist_ok=True)
    mlflow.set_tracking_uri(os.environ.get("MLFLOW_TRACKING_URI_DB", "sqlite:///mlruns/mlflow.db"))
    name = f"mpr-{split.name}-{split.label_window}y"
    exp = mlflow.get_experiment_by_name(name)
    if exp is None:
        location = f"s3://{s.lake_bucket}/mlflow/{name}" if s.lake_bucket else None
        mlflow.create_experiment(name, artifact_location=location)
    mlflow.set_experiment(name)
    with mlflow.start_run(run_name=datetime.now(UTC).strftime("%Y%m%d-%H%M%S")) as run:
        mlflow.log_params({f"split.{k}": str(v) for k, v in report["split"].items()})
        mlflow.log_params({f"lgbm.{k}": v for k, v in lgbm.params.items()})
        for model_name, r in report["results"].items():
            mlflow.log_metric(f"{model_name}.valid_pr_auc", r["valid_pr_auc"])
            mlflow.log_metric(f"{model_name}.test_pr_auc", r["test"]["pr_auc"])
            for k, m in r["test"]["at_k"].items():
                mlflow.log_metric(f"{model_name}.test_precision_{k}", m["precision"])
                mlflow.log_metric(f"{model_name}.test_recall_{k}", m["recall"])
        mlflow.log_dict(report, "report.json")
        info = mlflow.lightgbm.log_model(
            lgbm.model,
            name="model",
            # only the real model (all years, 2-year labels) is registered
            registered_model_name=MODEL_NAME
            if (split.name, split.label_window) == ("all", 2)
            else None,
        )
        return {
            "experiment": name,
            "run_id": run.info.run_id,
            "model_uri": info.model_uri,
            "registered_version": info.registered_model_version,
            "artifact_uri": run.info.artifact_uri,
        }


MODEL_LABELS = {
    "baseline": "Peer-outlier rule (baseline, no ML)",
    "logistic_regression": "Logistic regression",
    "lightgbm": "LightGBM (main)",
    "isolation_forest": "Isolation Forest (unsupervised)",
}


def to_markdown(report: dict[str, Any]) -> str:
    sp, d = report["split"], report["data"]
    lines = [
        f"# Results: {sp['name']} scope, {sp['label_window_years']}-year label window",
        "",
        f"_{DISCLAIMER}_",
        "",
        f"Train {sp['train_years'][0]}–{sp['train_years'][-1]} ({d['train_rows']:,} rows after "
        f"downsampling negatives to {sp['neg_rate']:.0%}, {d['train_positives']} positives), "
        f"validate {sp['valid_year']} ({d['valid_rows']:,} rows, {d['valid_positives']} positives), "
        f"test {sp['test_year']} ({d['test_rows']:,} rows, {d['test_positives']} positives, "
        f"full year). {d['features']} features. Run {report['started_at'][:16]} UTC.",
        "",
        "## Test year",
        "",
        "| Model | PR-AUC (95% CI) | P@100 | P@500 | P@1% | R@1% | Lift@1% | Valid PR-AUC |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for name, r in report["results"].items():
        t = r["test"]
        k = t["at_k"]
        lo, hi = t["pr_auc_ci"]
        lines.append(
            f"| {MODEL_LABELS[name]} | {fmt(t['pr_auc'])} ({fmt(lo)}–{fmt(hi)}) "
            f"| {pct(k['top_100']['precision'])} ({int(k['top_100']['hits'])}) "
            f"| {pct(k['top_500']['precision'])} ({int(k['top_500']['hits'])}) "
            f"| {pct(k['top_1pct']['precision'])} ({int(k['top_1pct']['hits'])} of {k['top_1pct']['k']:,}) "
            f"| {pct(k['top_1pct']['recall'])} | {k['top_1pct']['lift']:.1f}× | {fmt(r['valid_pr_auc'])} |"
        )
    base = next(iter(report["results"].values()))["test"]["base_rate"]
    lines += [
        "",
        f"Base rate {base:.4%} (a random list's expected precision). P@k = share of the top k later "
        "excluded for fraud (hits in brackets); R@1% = share of all positives found in the top 1%; "
        "lift = P@1% / base rate. CIs: 500 Poisson-bootstrap replicates.",
        "",
        "## Fairness (LightGBM, flagged = top 1%)",
        "",
    ]
    for group, rows in report["fairness"].items():
        lines += [
            f"**By {group}**",
            "",
            "| Group | Rows | Positives | Flag rate | Precision | Recall |",
            "|---|---:|---:|---:|---:|---:|",
        ]
        for r in rows[:15]:
            lines.append(
                f"| {r['group']} | {r['rows']:,} | {r['positives']} | {pct(r['flag_rate'])} "
                f"| {pct(r['precision'])} | {pct(r['recall'])} |"
            )
        lines.append("")
    lines += [
        "## Most important features (mean |SHAP|, validation sample)",
        "",
        "| Feature | Mean abs SHAP |",
        "|---|---:|",
    ]
    lines += [
        f"| {r['label'] or r['feature']} | {r['mean_abs_shap']:.3f} |" for r in report["importance"]
    ]
    lines += ["", "## Top 10 of the test year with reasons", ""]
    for r in report["top_list"]:
        outcome = "later excluded for fraud" if r["label"] else "not excluded in the window"
        lines.append(
            f"{r['rank']}. {r['specialty']}, {r['state']} (score {r['score']:.3f}; {outcome})"
        )
        lines += [f"   - {x['sentence']}" for x in r["reasons"]]
    tm = report["timing"]
    lines += [
        "",
        "## Cost and timing",
        "",
        f"- Data load {tm['load_seconds']:.0f} s; whole run {tm['total_seconds']:.0f} s; peak memory {tm['peak_memory_mb']:,} MB.",
        "- Fit seconds: "
        + ", ".join(f"{MODEL_LABELS[n]} {r['fit_seconds']}" for n, r in report["results"].items()),
        f"- Optuna trials: {report['optuna_trials']}.",
    ]
    if "mlflow_error" in report:
        lines.append(f"- MLflow logging failed: {report['mlflow_error']}")
    if "mlflow" in report:
        m = report["mlflow"]
        lines.append(
            f"- MLflow: experiment `{m['experiment']}`, run `{m['run_id']}`, model `{m['model_uri']}` (registered version {m['registered_version']})."
        )
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--scope", choices=["dev", "all"], default="dev")
    parser.add_argument("--window", type=int, choices=[2, 3], default=2)
    parser.add_argument("--trials", type=int, default=25)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--refresh", action="store_true", help="ignore the local data cache")
    parser.add_argument("--no-mlflow", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    # boto3 reads AWS_PROFILE when its first session is created, so set it before anything runs.
    settings = get_settings()
    if settings.aws_profile:
        os.environ.setdefault("AWS_PROFILE", settings.aws_profile)
    os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
    split = SPLITS[(args.scope, args.window)]
    report = run(
        split,
        trials=args.trials,
        seed=args.seed,
        refresh=args.refresh,
        use_mlflow=not args.no_mlflow,
    )
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    stem = REPORT_DIR / f"{split.name}_{split.label_window}y"
    stem.with_suffix(".json").write_text(json.dumps(report, indent=2, default=str))
    stem.with_suffix(".md").write_text(to_markdown(report))
    print(to_markdown(report))


if __name__ == "__main__":
    main()
