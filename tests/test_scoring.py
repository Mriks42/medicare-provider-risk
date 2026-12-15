"""Batch scoring: ranks with ties, tiers, reasons from TreeSHAP, PSI drift, scoring years."""

from __future__ import annotations

import json
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd
import pytest

from mpr_ml.data import FeatureSet
from mpr_ml.explain import shap_values
from mpr_ml.feature_text import FeatureSpec
from mpr_ml.registry import json_safe
from mpr_ml.scoring import (
    assign_tiers,
    competition_rank,
    contributions,
    feature_drift,
    files_hash,
    fingerprint,
    percentile_from_rank,
    psi,
    reasons_for_rows,
    score_year,
    scoring_years,
    tier_cutoffs,
)

CATALOG = {
    "pay_z": FeatureSpec(
        "pay_z",
        "peers",
        "Pay z",
        "z",
        "Pay was {abs} SD {direction} {specialty} peers in {state}.",
        "",
    ),
    "services": FeatureSpec("services", "volume", "Services", "count", "{value} services.", ""),
    "growth": FeatureSpec(
        "growth", "change", "Growth", "change", "Payment went {direction} {abs}.", ""
    ),
    "specialty": FeatureSpec(
        "specialty", "context", "Specialty", "text", "Specialty: {value}.", ""
    ),
    "state": FeatureSpec("state", "context", "State", "text", "State: {value}.", ""),
}
FEATURES = FeatureSet(numeric=["pay_z", "services", "growth"], categorical=["specialty", "state"])


def test_competition_rank_shares_the_best_rank_and_puts_nan_last() -> None:
    ranks = competition_rank([0.2, 0.9, 0.5, 0.9, np.nan, 0.1])
    assert ranks.tolist() == [4, 1, 3, 1, 6, 5]


def test_percentile_is_100_at_the_top_and_tied_rows_share_it() -> None:
    ranks = competition_rank([0.9, 0.9, 0.5, 0.1])
    assert percentile_from_rank(ranks).tolist() == [100.0, 100.0, 50.0, 25.0]


def test_tiers_follow_rank_cutoffs() -> None:
    assert tier_cutoffs(1000) == [("high", 10), ("elevated", 50)]
    assert tier_cutoffs(50) == [("high", 1), ("elevated", 3)]  # at least one high
    ranks = np.arange(1, 1001)
    tiers = assign_tiers(ranks)
    assert (tiers == "high").sum() == 10 and (tiers == "elevated").sum() == 40
    assert tiers[0] == "high" and tiers[10] == "elevated" and tiers[50] == "low"


def test_ties_at_a_tier_boundary_all_join_the_higher_tier() -> None:
    scores = np.r_[np.linspace(1.0, 0.9, 9), np.full(5, 0.5), np.linspace(0.4, 0.0, 986)]
    tiers = assign_tiers(competition_rank(scores))
    assert (tiers == "high").sum() == 14  # rank 10 is shared by 5 providers


def test_reasons_skip_context_features_negative_values_and_missing_values() -> None:
    frame = pd.DataFrame(
        {
            "npi": ["1", "2"],
            "data_year": [2024, 2024],
            "pay_z": [3.2, np.nan],
            "services": [1500.0, 20.0],
            "growth": [-0.8, 0.5],
            "specialty": pd.Categorical(["Cardiology", "Cardiology"]),
            "state": pd.Categorical(["TX", None]),
        }
    )
    names = FEATURES.all
    contrib = np.array(
        [
            # pay_z, services, growth, specialty (context), state (context)
            [0.40, 0.10, -0.20, 0.90, 0.05],
            [0.80, -0.10, 0.30, 0.50, 0.00],  # pay_z is missing for this row: no sentence
        ]
    )
    reasons = reasons_for_rows(contrib, frame, names, CATALOG, n=3)
    assert [r["feature"] for r in reasons[0]] == ["pay_z", "services"]
    assert reasons[0][0]["sentence"] == "Pay was 3.2 SD above Cardiology peers in TX."
    assert [r["feature"] for r in reasons[1]] == ["growth"]
    assert reasons[1][0]["sentence"] == "Payment went up 50%."


def _toy_model(seed: int = 0) -> tuple[lgb.LGBMClassifier, pd.DataFrame]:
    rng = np.random.default_rng(seed)
    n = 3000
    df = pd.DataFrame(
        {
            "npi": [str(10_000 + i) for i in range(n)],
            "data_year": 2024,
            "pay_z": rng.normal(size=n).astype(np.float32),
            "services": rng.integers(10, 5000, size=n).astype(np.float32),
            "growth": rng.normal(scale=0.3, size=n).astype(np.float32),
            "specialty": pd.Categorical(
                rng.choice(["Cardiology", "Family Practice", "Podiatry"], n)
            ),
            "state": pd.Categorical(rng.choice(["TX", "IL", "CA"], n)),
        }
    )
    logit = 1.5 * df["pay_z"] + 0.0004 * df["services"] - 3
    y = (rng.random(n) < 1 / (1 + np.exp(-logit))).astype(int)
    model = lgb.LGBMClassifier(n_estimators=15, num_leaves=6, verbose=-1, random_state=seed)
    model.fit(df[FEATURES.all], y)
    return model, df


def test_lightgbm_contributions_match_the_shap_package() -> None:
    model, df = _toy_model()
    x = df[FEATURES.all].iloc[:200]
    assert np.allclose(contributions(model, x), shap_values(model, x), atol=1e-6)


def test_categories_are_remapped_to_the_training_categories() -> None:
    model, df = _toy_model()
    x = df[FEATURES.all].iloc[:300].copy()
    reordered = x.copy()
    reordered["specialty"] = pd.Categorical(
        x["specialty"].astype(str), categories=["Podiatry", "Family Practice", "Cardiology"]
    )
    assert np.allclose(model.predict_proba(x)[:, 1], model.predict_proba(reordered)[:, 1])


def test_score_year_outputs_one_row_per_provider_with_consistent_tiers() -> None:
    model, df = _toy_model()
    scored = score_year(model, df, FEATURES, CATALOG, data_year=2024, chunk_rows=700)
    out = scored.frame
    assert len(out) == len(df) and out["npi"].is_unique
    assert set(out["tier"]) <= {"high", "elevated", "low"}
    assert out["rank"].min() == 1 and (out["n_scored"] == len(df)).all()
    assert sum(scored.tier_counts.values()) == len(df)
    high = out[out["tier"] == "high"]
    assert high["score"].min() >= out.loc[out["tier"] != "high", "score"].max()
    top = out.sort_values("rank").iloc[0]
    reasons = json.loads(top["reasons"])
    assert reasons and top["top_reason"] == reasons[0]["sentence"]
    assert all(r["contribution"] > 0 for r in reasons)
    assert all(r["feature"] not in ("specialty", "state") for r in reasons)


def test_psi_is_zero_for_the_same_distribution_and_large_for_a_shift() -> None:
    rng = np.random.default_rng(1)
    ref = rng.normal(size=20000)
    assert psi(ref, rng.normal(size=20000)) < 0.01
    assert psi(ref, rng.normal(loc=1.0, size=20000)) > 0.25


def test_psi_notices_a_change_in_missing_values() -> None:
    ref = np.r_[np.arange(1000.0), np.full(10, np.nan)]
    cur = np.r_[np.arange(1000.0), np.full(500, np.nan)]
    assert psi(ref, cur) > 0.1


def test_feature_drift_reports_levels_sorted_by_psi() -> None:
    rng = np.random.default_rng(2)
    ref = pd.DataFrame({"a": rng.normal(size=5000), "b": rng.normal(size=5000)})
    cur = pd.DataFrame({"a": rng.normal(size=5000), "b": rng.normal(loc=2, size=5000)})
    rows = feature_drift(ref, cur, ["a", "b"], {"a": "A", "b": "B"})
    assert [r["feature"] for r in rows] == ["b", "a"]
    assert rows[0]["level"] == "major" and rows[1]["level"] == "stable"


def test_scoring_years_skip_training_years_and_refuse_them_when_asked() -> None:
    train = list(range(2014, 2022))
    assert scoring_years(list(range(2013, 2025)), train) == [2022, 2023, 2024]
    with pytest.raises(ValueError, match="used to train"):
        scoring_years(list(range(2013, 2025)), train, [2021, 2024])
    with pytest.raises(ValueError, match="no features"):
        scoring_years(list(range(2013, 2025)), train, [2025])


def test_reports_lose_nan_so_postgres_jsonb_accepts_them() -> None:
    report = {"recall": float("nan"), "groups": [{"lift": float("inf")}, {"lift": 2.5}], "n": 3}
    clean = json_safe(report)
    assert clean == {"recall": None, "groups": [{"lift": None}, {"lift": 2.5}], "n": 3}
    json.dumps(clean, allow_nan=False)  # strict JSON now


def test_fingerprint_changes_with_the_model_inputs_or_feature_code_only() -> None:
    inputs = [(2023, 10, 123), (2024, 11, 456)]
    base = fingerprint(["m", "2", "run"], [2024], inputs, "code-1")
    assert base == fingerprint(["m", "2", "run"], [2024], list(inputs), "code-1")
    assert base != fingerprint(["m", "3", "run2"], [2024], inputs, "code-1")
    assert base != fingerprint(
        ["m", "2", "run"], [2024], [(2023, 10, 123), (2024, 11, 457)], "code-1"
    )
    assert base != fingerprint(["m", "2", "run"], [2024], inputs, "code-2")


def test_files_hash_depends_on_contents_not_paths(tmp_path: Path) -> None:
    a, b = tmp_path / "a" / "f.sql", tmp_path / "b" / "f.sql"
    a.parent.mkdir()
    b.parent.mkdir()
    a.write_text("select 1")
    b.write_text("select 1")
    assert files_hash([a]) == files_hash([b])
    b.write_text("select 2")
    assert files_hash([a]) != files_hash([b])
