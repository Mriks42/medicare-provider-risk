"""SHAP explanations for the LightGBM model, turned into plain-English reasons (no LLM).

For a provider-year, the reasons are the features that pushed its score UP the most, each
rendered with the feature catalog sentence and the provider's own value, e.g.
"Services per beneficiary was 12.9 standard deviations above the average for Anesthesiology
providers in MO." Global importance (mean |SHAP|) goes into the model card.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import numpy.typing as npt
import pandas as pd
import shap

from mpr_ml.data import FeatureSet
from mpr_ml.feature_text import FeatureSpec, load_catalog, render

# Inputs that describe who the provider is rather than what they billed. The model may use them,
# but "Specialty: Family Practice." is not a reason an investigator can act on.
NOT_REASONS_GROUPS = {"context"}
NOT_REASONS_FEATURES = {
    "n_peers_spec_state",
    "n_peers_spec",
    "years_billed_to_date",
    "has_prior_year",
}


def can_be_reason(spec: FeatureSpec) -> bool:
    return spec.group not in NOT_REASONS_GROUPS and spec.feature not in NOT_REASONS_FEATURES


def shap_values(model: Any, x: pd.DataFrame) -> npt.NDArray[np.float64]:
    explainer = shap.TreeExplainer(model)
    values = explainer.shap_values(x)
    if isinstance(values, list):  # older shap: one array per class
        values = values[1]
    arr = np.asarray(values, dtype=np.float64)
    if arr.ndim == 3:  # (rows, features, classes)
        arr = arr[:, :, 1]
    return arr


def top_reasons(
    row: pd.Series,
    contributions: npt.NDArray[np.float64],
    feature_names: list[str],
    catalog: dict[str, FeatureSpec],
    n: int = 3,
) -> list[dict[str, Any]]:
    """The n features that raised this row's score most, with a sentence for each."""
    order = np.argsort(-contributions)
    reasons: list[dict[str, Any]] = []
    for i in order:
        if contributions[i] <= 0 or len(reasons) >= n:
            break
        name = feature_names[i]
        if name not in catalog or not can_be_reason(catalog[name]):
            continue
        sentence = render(catalog[name], row.to_dict())
        if not sentence:
            continue
        reasons.append({"feature": name, "shap": float(contributions[i]), "sentence": sentence})
    return reasons


def explain_rows(
    model: Any, rows: pd.DataFrame, features: FeatureSet, n: int = 3
) -> list[list[dict[str, Any]]]:
    catalog = load_catalog()
    values = shap_values(model, rows[features.all])
    return [
        top_reasons(rows.iloc[i], values[i], features.all, catalog, n) for i in range(len(rows))
    ]


def global_importance(
    model: Any, x: pd.DataFrame, features: FeatureSet, top: int = 15
) -> list[dict[str, Any]]:
    catalog = load_catalog()
    values = shap_values(model, x[features.all])
    mean_abs = np.abs(values).mean(axis=0)
    order = np.argsort(-mean_abs)[:top]
    return [
        {
            "feature": features.all[i],
            "label": catalog[features.all[i]].label if features.all[i] in catalog else "",
            "mean_abs_shap": float(mean_abs[i]),
        }
        for i in order
    ]
