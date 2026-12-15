"""The four scorers compared in M4 (PLAN.md section 8). Higher score = higher risk.

1. Peer-outlier baseline (no ML): the provider's largest positive deviation from peers on the
   billing measures, using the specialty x state z-score when there is one, else the national.
2. Logistic regression: signed-log + standardized numeric features, missing-value indicators,
   one-hot specialty group / urban-rural / location type; C chosen on the validation year.
3. LightGBM (main): gradient-boosted trees with native categoricals (specialty, state, ...),
   tuned with Optuna on the validation year, early stopping on a weighted validation sample.
4. Isolation Forest: unsupervised anomaly score, labels unused; for comparison only.

Training uses the downsampled set with weights (negatives x 1/neg_rate). Model selection uses the
FULL validation year. The test year is never used here.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

import lightgbm as lgb
import numpy as np
import numpy.typing as npt
import optuna
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import IsolationForest
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import FunctionTransformer, OneHotEncoder, StandardScaler

from mpr_ml.data import FeatureSet

BASELINE_MEASURES = [
    "pay_per_bene",
    "std_pay_per_bene",
    "services_per_bene",
    "pay_per_service",
    "services_per_code",
    "charge_to_allowed",
    "payment_amount",
    "benes",
]
LR_CATEGORICAL = ["specialty_group", "ruca_class", "state_kind"]

log = logging.getLogger(__name__)


def baseline_scores(df: pd.DataFrame) -> npt.NDArray[np.float64]:
    """Largest peer z-score across the billing measures (state peers, else national peers)."""
    cols = []
    for m in BASELINE_MEASURES:
        z = df[f"{m}_z_spec_state"].astype("float64").fillna(df[f"{m}_z_spec"].astype("float64"))
        cols.append(z.to_numpy())
    z_all = np.vstack(cols).T
    best = np.nanmax(np.where(np.isnan(z_all), -np.inf, z_all), axis=1)
    return np.where(np.isinf(best), np.nan, best)


def _signed_log(x: Any) -> Any:
    return np.sign(x) * np.log1p(np.abs(x))


def _lr_frame(df: pd.DataFrame, features: FeatureSet) -> pd.DataFrame:
    out = df[features.numeric].astype("float64").copy()
    for c in LR_CATEGORICAL:
        out[c] = df[c].astype("object").fillna("missing")
    return out


def _lr_pipeline(features: FeatureSet, c: float) -> Pipeline:
    numeric = Pipeline(
        [
            ("signed_log", FunctionTransformer(_signed_log)),
            ("impute", SimpleImputer(strategy="median", add_indicator=True)),
            ("scale", StandardScaler()),
        ]
    )
    pre = ColumnTransformer(
        [
            ("num", numeric, features.numeric),
            ("cat", OneHotEncoder(handle_unknown="ignore", min_frequency=50), LR_CATEGORICAL),
        ]
    )
    return Pipeline([("pre", pre), ("lr", LogisticRegression(C=c, max_iter=3000))])


@dataclass
class Fitted:
    name: str
    model: Any
    params: dict[str, Any] = field(default_factory=dict)
    valid_pr_auc: float = float("nan")
    fit_seconds: float = 0.0

    def score(self, df: pd.DataFrame, features: FeatureSet) -> npt.NDArray[np.float64]:
        if self.name == "baseline":
            return baseline_scores(df)
        if self.name == "logistic_regression":
            return np.asarray(self.model.predict_proba(_lr_frame(df, features))[:, 1])
        if self.name == "lightgbm":
            return np.asarray(self.model.predict_proba(df[features.all])[:, 1])
        if self.name == "isolation_forest":
            imputer, forest = self.model
            x = imputer.transform(df[features.numeric].astype("float64"))
            return -np.asarray(forest.score_samples(x))
        raise ValueError(self.name)


def _valid_ap(y: npt.ArrayLike, s: npt.ArrayLike) -> float:
    s = np.nan_to_num(np.asarray(s, dtype=np.float64), nan=-1e18)
    return float(average_precision_score(y, s))


def fit_logistic(
    train: pd.DataFrame, valid: pd.DataFrame, features: FeatureSet, cs: tuple[float, ...]
) -> Fitted:
    best: Fitted | None = None
    x_train = _lr_frame(train, features)
    x_valid = _lr_frame(valid, features)
    for c in cs:
        pipe = _lr_pipeline(features, c)
        pipe.fit(x_train, train["label"], lr__sample_weight=train["weight"])
        ap = _valid_ap(valid["label"], pipe.predict_proba(x_valid)[:, 1])
        log.info("logistic regression C=%s: validation PR-AUC %.5f", c, ap)
        if best is None or ap > best.valid_pr_auc:
            best = Fitted("logistic_regression", pipe, {"C": c}, ap)
    assert best is not None
    return best


def _valid_sample(valid: pd.DataFrame, rate: float, seed: int) -> pd.DataFrame:
    """Weighted validation sample for early stopping (all positives + `rate` of negatives)."""
    rng = np.random.default_rng(seed)
    keep = (valid["label"].to_numpy() == 1) | (rng.random(len(valid)) < rate)
    sample = valid.loc[keep].copy()
    sample["weight"] = np.where(sample["label"] == 1, 1.0, 1.0 / rate)
    return sample


def fit_lightgbm(
    train: pd.DataFrame,
    valid: pd.DataFrame,
    features: FeatureSet,
    *,
    n_trials: int,
    seed: int,
    n_jobs: int = 8,
) -> tuple[Fitted, optuna.Study]:
    x, y, w = train[features.all], train["label"], train["weight"]
    es = _valid_sample(valid, 0.1, seed)
    x_es, y_es, w_es = es[features.all], es["label"], es["weight"]
    x_valid, y_valid = valid[features.all], valid["label"]
    models: dict[int, lgb.LGBMClassifier] = {}

    def objective(trial: optuna.Trial) -> float:
        params: dict[str, Any] = {
            "objective": "binary",
            "n_estimators": 1500,
            "learning_rate": trial.suggest_float("learning_rate", 0.01, 0.15, log=True),
            "num_leaves": trial.suggest_int("num_leaves", 4, 64, log=True),
            "min_child_samples": trial.suggest_int("min_child_samples", 20, 1000, log=True),
            "colsample_bytree": trial.suggest_float("colsample_bytree", 0.3, 1.0),
            "subsample": trial.suggest_float("subsample", 0.5, 1.0),
            "subsample_freq": 1,
            "reg_lambda": trial.suggest_float("reg_lambda", 1e-3, 30.0, log=True),
            "scale_pos_weight": trial.suggest_float("scale_pos_weight", 1.0, 50.0, log=True),
            "random_state": seed,
            "n_jobs": n_jobs,
            "verbose": -1,
        }
        model = lgb.LGBMClassifier(**params)
        model.fit(
            x,
            y,
            sample_weight=w,
            eval_set=[(x_es, y_es)],
            eval_sample_weight=[w_es],
            eval_metric="average_precision",
            callbacks=[lgb.early_stopping(100, first_metric_only=False, verbose=False)],
        )
        ap = _valid_ap(y_valid, np.asarray(model.predict_proba(x_valid))[:, 1])
        trial.set_user_attr("best_iteration", int(model.best_iteration_ or params["n_estimators"]))
        models[trial.number] = model
        return ap

    optuna.logging.set_verbosity(optuna.logging.WARNING)
    study = optuna.create_study(direction="maximize", sampler=optuna.samplers.TPESampler(seed=seed))
    study.optimize(objective, n_trials=n_trials)
    best = study.best_trial
    log.info("LightGBM best validation PR-AUC %.5f (trial %d)", best.value, best.number)
    params = {**best.params, "best_iteration": best.user_attrs.get("best_iteration")}
    return Fitted("lightgbm", models[best.number], params, float(best.value or 0.0)), study


def fit_isolation_forest(
    train: pd.DataFrame, valid: pd.DataFrame, features: FeatureSet, seed: int
) -> Fitted:
    imputer = SimpleImputer(strategy="median")
    x = imputer.fit_transform(train[features.numeric].astype("float64"))
    forest = IsolationForest(n_estimators=300, max_samples=512, random_state=seed, n_jobs=-1)
    forest.fit(x)
    fitted = Fitted("isolation_forest", (imputer, forest), {"n_estimators": 300})
    fitted.valid_pr_auc = _valid_ap(valid["label"], fitted.score(valid, features))
    return fitted
