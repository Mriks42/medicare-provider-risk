"""Ranking metrics, the peer-outlier baseline and SHAP reasons, on small hand-checkable inputs."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest
from sklearn.metrics import average_precision_score

from mpr_ml.data import Split
from mpr_ml.explain import top_reasons
from mpr_ml.feature_text import load_catalog
from mpr_ml.metrics import (
    average_precision,
    flagged_mask,
    group_report,
    ranking_report,
    top_k_sizes,
)
from mpr_ml.models import BASELINE_MEASURES, baseline_scores


def test_top_k_sizes() -> None:
    assert top_k_sizes(1_259_128) == {"top_100": 100, "top_500": 500, "top_1pct": 12591}
    assert top_k_sizes(50) == {"top_100": 50, "top_500": 50, "top_1pct": 1}


def test_average_precision_matches_sklearn() -> None:
    rng = np.random.default_rng(0)
    y = (rng.random(5000) < 0.01).astype(float)
    s = rng.random(5000) + y * rng.random(5000)
    order = np.argsort(-s, kind="stable")
    assert average_precision(y[order]) == pytest.approx(average_precision_score(y, s), rel=1e-9)


def test_ranking_report_counts_hits_at_the_top() -> None:
    # 1,000 rows, 10 positives; a perfect score ranks all positives first.
    y = np.zeros(1000)
    y[:10] = 1
    perfect = ranking_report(y, -np.arange(1000), n_boot=50)
    assert perfect.positives == 10 and perfect.base_rate == pytest.approx(0.01)
    assert perfect.pr_auc == pytest.approx(1.0)
    assert perfect.at_k["top_100"]["hits"] == 10
    assert perfect.at_k["top_1pct"]["precision"] == 1.0  # top 1% = 10 rows
    assert perfect.at_k["top_1pct"]["lift"] == pytest.approx(100.0)
    assert perfect.at_k["top_1pct"]["recall"] == 1.0
    worst = ranking_report(y, np.arange(1000), n_boot=50)
    assert worst.at_k["top_1pct"]["hits"] == 0


def test_bootstrap_interval_contains_the_estimate() -> None:
    rng = np.random.default_rng(1)
    y = (rng.random(20000) < 0.005).astype(float)
    s = rng.random(20000) + 2 * y * (rng.random(20000) < 0.5)
    r = ranking_report(y, s, n_boot=200)
    lo, hi = r.pr_auc_ci
    assert lo <= r.pr_auc <= hi and hi - lo > 0


def test_nan_scores_rank_last() -> None:
    y = np.array([1, 0, 0, 0])
    r = ranking_report(y, np.array([np.nan, 0.1, 0.2, 0.3]), n_boot=10)
    assert r.at_k["top_100"]["hits"] == 1 and r.pr_auc == pytest.approx(0.25)


def test_flagged_mask_and_group_report() -> None:
    y = np.array([1, 0, 0, 0, 1, 0, 0, 0, 0, 0])
    s = np.array([9, 1, 1, 1, 1, 1, 1, 1, 1, 8], dtype=float)
    assert flagged_mask(s, 0.2).sum() == 2
    rows = {r["group"]: r for r in group_report(y, s, list("AAAAABBBBB"), share=0.2)}
    assert (
        rows["A"]["flagged"] == 1 and rows["A"]["precision"] == 1.0 and rows["A"]["recall"] == 0.5
    )
    assert rows["B"]["flagged"] == 1 and rows["B"]["precision"] == 0.0
    assert math.isnan(rows["B"]["recall"])  # group B has no positives


def test_baseline_uses_state_peers_then_national() -> None:
    cols = {}
    for m in BASELINE_MEASURES:
        cols[f"{m}_z_spec_state"] = [np.nan, 0.5, np.nan]
        cols[f"{m}_z_spec"] = [2.0, 9.0, np.nan]
    df = pd.DataFrame(cols)
    df.loc[1, "benes_z_spec_state"] = 3.0
    scores = baseline_scores(df)
    assert scores[0] == 2.0  # no state value: national
    assert scores[1] == 3.0  # state value wins over the national 9.0
    assert np.isnan(scores[2])  # nothing to compare


def test_split_columns() -> None:
    assert Split((2021,), 2022, 2023).label_col == "label"
    three = Split((2014,), 2021, 2022, label_window=3)
    assert (three.label_col, three.eval_col) == ("label_3y", "in_training_eval_3y")


def test_top_reasons_use_only_positive_contributions() -> None:
    catalog = load_catalog()
    row = pd.Series(
        {
            "specialty": "Internal Medicine",
            "state": "IL",
            "pay_per_bene": 1833.3,
            "pay_per_bene_z_spec_state": 2.3,
            "benes": 19.0,
        }
    )
    names = ["pay_per_bene", "pay_per_bene_z_spec_state", "benes"]
    reasons = top_reasons(row, np.array([0.4, 0.9, -0.5]), names, catalog, n=3)
    assert [r["feature"] for r in reasons] == ["pay_per_bene_z_spec_state", "pay_per_bene"]
    assert reasons[1]["sentence"] == "Medicare paid $1,833 per beneficiary."


def test_context_features_are_not_reasons() -> None:
    catalog = load_catalog()
    row = pd.Series(
        {
            "specialty": "Family Practice",
            "state": "CA",
            "n_peers_spec_state": 80.0,
            "dual_share": 0.9,
        }
    )
    names = ["specialty", "n_peers_spec_state", "dual_share"]
    reasons = top_reasons(row, np.array([0.9, 0.8, 0.1]), names, catalog, n=3)
    assert [r["feature"] for r in reasons] == ["dual_share"]
