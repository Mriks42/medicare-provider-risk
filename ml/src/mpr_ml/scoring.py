"""Batch scoring: score, rank, percentile, tier and plain-English reasons for every provider-year.

- score: the LightGBM probability-like output. Only the ranking is meaningful (training used
  downsampled, weighted negatives), so the app shows rank, percentile and tier, not the number.
- rank: 1 = highest risk within the data year. Tied scores share the best rank ("1, 1, 3").
  The champion has few trees, so ties are common and a tier can hold slightly more than its share.
- percentile: share of the year's providers scored at or below this provider, 0-100 (100 = top).
- tier: by rank. high = top 1%, elevated = top 5% (after high), low = the rest.
- reasons: the features that pushed this provider's score UP the most (SHAP values from
  LightGBM's own TreeSHAP, `pred_contrib=True`), rendered with the feature catalog sentences.
  Context features (specialty, state, ...) are inputs but never reasons. No LLM.

Drift: population stability index (PSI) of each feature, latest year vs the year before, on the
earlier year's deciles plus a missing-value bucket. < 0.1 stable, 0.1-0.25 moderate, >= 0.25 major.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
import numpy.typing as npt
import pandas as pd

from mpr_ml.data import FeatureSet
from mpr_ml.explain import can_be_reason
from mpr_ml.feature_text import FeatureSpec, render

TIERS: tuple[tuple[str, float], ...] = (("high", 0.01), ("elevated", 0.05))
DEFAULT_TIER = "low"
N_REASONS = 3
# Rendering can fail for a candidate (missing value), so look a little further down the list.
REASON_CANDIDATES = 6

FloatArray = npt.NDArray[np.float64]
IntArray = npt.NDArray[np.int64]


def competition_rank(scores: npt.ArrayLike) -> IntArray:
    """1 = highest score; ties share the lowest rank number; NaN scores rank last."""
    s = np.asarray(scores, dtype=np.float64)
    s = np.where(np.isnan(s), -np.inf, s)
    n = len(s)
    order = np.argsort(-s, kind="stable")
    ordered = s[order]
    new_value = np.ones(n, dtype=bool)
    new_value[1:] = ordered[1:] != ordered[:-1]
    positions = np.arange(1, n + 1, dtype=np.int64)
    ranks_sorted = np.maximum.accumulate(np.where(new_value, positions, 0))
    ranks = np.empty(n, dtype=np.int64)
    ranks[order] = ranks_sorted
    return ranks


def percentile_from_rank(ranks: IntArray) -> FloatArray:
    n = len(ranks)
    return 100.0 * (n - ranks + 1) / n if n else np.zeros(0)


def tier_cutoffs(n: int, tiers: Sequence[tuple[str, float]] = TIERS) -> list[tuple[str, int]]:
    """Largest rank in each tier, e.g. n=1000 -> [('high', 10), ('elevated', 50)]."""
    return [(name, max(1, math.ceil(share * n))) for name, share in tiers]


def assign_tiers(ranks: IntArray, tiers: Sequence[tuple[str, float]] = TIERS) -> npt.NDArray[Any]:
    out = np.full(len(ranks), DEFAULT_TIER, dtype=object)
    for name, cutoff in reversed(tier_cutoffs(len(ranks), tiers)):
        out[ranks <= cutoff] = name
    return out


def contributions(model: Any, x: pd.DataFrame) -> FloatArray:
    """SHAP values (log-odds) per feature, from LightGBM's TreeSHAP. Drops the bias column."""
    raw = np.asarray(model.predict(x, pred_contrib=True), dtype=np.float64)
    return raw[:, :-1]


def reason_mask(
    feature_names: Sequence[str], catalog: Mapping[str, FeatureSpec]
) -> npt.NDArray[np.bool_]:
    return np.array(
        [name in catalog and can_be_reason(catalog[name]) for name in feature_names], dtype=bool
    )


def reasons_for_rows(
    contrib: FloatArray,
    frame: pd.DataFrame,
    feature_names: Sequence[str],
    catalog: Mapping[str, FeatureSpec],
    n: int = N_REASONS,
) -> list[list[dict[str, Any]]]:
    """For each row: up to n features with a positive contribution, highest first, as sentences."""
    allowed = reason_mask(feature_names, catalog)
    masked = np.where(allowed[None, :], contrib, -np.inf)
    k = min(REASON_CANDIDATES, int(allowed.sum()))
    if k == 0 or len(frame) == 0:
        return [[] for _ in range(len(frame))]
    top = np.argpartition(-masked, k - 1, axis=1)[:, :k]
    top_vals = np.take_along_axis(masked, top, axis=1)
    order = np.argsort(-top_vals, axis=1, kind="stable")
    top = np.take_along_axis(top, order, axis=1)
    top_vals = np.take_along_axis(top_vals, order, axis=1)

    needed = {feature_names[j] for j in np.unique(top)}
    columns = {name: frame[name].to_numpy() for name in needed}
    specialty = frame["specialty"].astype("object").to_numpy()
    state = frame["state"].astype("object").to_numpy()
    year = frame["data_year"].to_numpy()

    out: list[list[dict[str, Any]]] = []
    for i in range(len(frame)):
        reasons: list[dict[str, Any]] = []
        for j, value in zip(top[i], top_vals[i], strict=True):
            if value <= 0 or len(reasons) >= n:
                break
            name = feature_names[j]
            row = {
                name: _plain(columns[name][i]),
                "specialty": specialty[i] if isinstance(specialty[i], str) else None,
                "state": state[i] if isinstance(state[i], str) else None,
                "data_year": int(year[i]),
            }
            sentence = render(catalog[name], row)
            if sentence:
                reasons.append(
                    {"feature": name, "contribution": round(float(value), 4), "sentence": sentence}
                )
        out.append(reasons)
    return out


def _plain(value: Any) -> Any:
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float) and math.isnan(value):
        return None
    return value


@dataclass
class ScoredYear:
    data_year: int
    frame: (
        pd.DataFrame
    )  # npi, data_year, score, rank, n_scored, percentile, tier, top_reason, reasons
    distinct_scores: int
    cutoffs: dict[str, int]
    tier_counts: dict[str, int]
    min_score_high: float


def score_year(
    model: Any,
    df: pd.DataFrame,
    features: FeatureSet,
    catalog: Mapping[str, FeatureSpec],
    *,
    data_year: int,
    n_reasons: int = N_REASONS,
    chunk_rows: int = 200_000,
) -> ScoredYear:
    """Score every row of one data year. `df` is prepared (float32 numerics, categoricals)."""
    x = df[features.all]
    score = np.asarray(model.predict_proba(x)[:, 1], dtype=np.float64)
    ranks = competition_rank(score)
    tiers = assign_tiers(ranks)
    # Reasons as JSON text chunk by chunk: a year of reason dicts would hold ~1 GB of objects.
    top_reason: list[str | None] = []
    reasons_json: list[str] = []
    for start in range(0, len(df), chunk_rows):
        part = df.iloc[start : start + chunk_rows]
        for r in reasons_for_rows(
            contributions(model, part[features.all]), part, features.all, catalog, n_reasons
        ):
            top_reason.append(r[0]["sentence"] if r else None)
            reasons_json.append(json.dumps(r, separators=(",", ":"), allow_nan=False))
    out = pd.DataFrame(
        {
            "npi": df["npi"].astype(str).to_numpy(),
            "data_year": np.full(len(df), data_year, dtype=np.int64),
            "score": score,
            "rank": ranks,
            "n_scored": np.full(len(df), len(df), dtype=np.int64),
            "percentile": percentile_from_rank(ranks),
            "tier": tiers.astype(str),
            "top_reason": top_reason,
            "reasons": reasons_json,
        }
    )
    cutoffs = dict(tier_cutoffs(len(df)))
    counts = out["tier"].value_counts()
    high = out.loc[out["tier"] == "high", "score"]
    return ScoredYear(
        data_year=data_year,
        frame=out,
        distinct_scores=int(np.unique(score).size),
        cutoffs=cutoffs,
        tier_counts={t: int(counts.get(t, 0)) for t in [*cutoffs, DEFAULT_TIER]},
        min_score_high=float(high.min()) if len(high) else float("nan"),
    )


# ---------------------------------------------------------------------------
# Which years, and whether anything changed
# ---------------------------------------------------------------------------
# Bump when ranking, tiers or reasons change: the next run re-scores even if nothing else did.
SCORING_VERSION = "1"


def scoring_years(
    available: Sequence[int], train_years: Sequence[int], requested: Sequence[int] = ()
) -> list[int]:
    """Years to score: those requested, or every year after the last training year.

    Years the model trained on are refused: their scores would look better than they are.
    """
    if requested:
        trained = sorted(set(requested) & set(train_years))
        if trained:
            raise ValueError(f"years {trained} were used to train the model")
        missing = sorted(set(requested) - set(available))
        if missing:
            raise ValueError(f"no features for years {missing}")
        return sorted(requested)
    last = max(train_years)
    return [y for y in sorted(available) if y > last]


def fingerprint(
    model_ids: Sequence[str],
    years: Sequence[int],
    input_hashes: Sequence[Sequence[Any]],
    feature_code_hash: str,
) -> str:
    """Identity of a scoring run's INPUTS: model, years, the billing rows the features are built
    from, the feature code, the scoring code and the tiers.

    Not the feature values themselves: a dbt rebuild recomputes peer statistics with parallel
    floating-point sums, so ~450 values per year change in the last bit (scores move by ~1e-19,
    no rank changes) and a hash of the feature table would differ every month.
    """
    payload = {
        "model": list(model_ids),
        "years": list(years),
        "inputs": [[str(v) for v in row] for row in input_hashes],
        "feature_code": feature_code_hash,
        "scoring_version": SCORING_VERSION,
        "tiers": [list(t) for t in TIERS],
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def files_hash(paths: Sequence[Any]) -> str:
    """SHA-256 over the contents of the given files, in order. Paths are left out on purpose:
    they differ between the laptop and the container, the contents don't."""
    h = hashlib.sha256()
    for path in paths:
        h.update(b"\0")
        try:
            with open(path, "rb") as f:
                h.update(f.read())
        except FileNotFoundError:
            h.update(b"<missing>")
    return h.hexdigest()


# ---------------------------------------------------------------------------
# Drift
# ---------------------------------------------------------------------------
PSI_EPS = 1e-4


def psi(reference: npt.ArrayLike, current: npt.ArrayLike, bins: int = 10) -> float:
    """Population stability index on the reference's quantile buckets plus a missing bucket."""
    ref = np.asarray(reference, dtype=np.float64)
    cur = np.asarray(current, dtype=np.float64)
    if ref.size == 0 or cur.size == 0:
        return float("nan")
    ref_ok, cur_ok = ref[np.isfinite(ref)], cur[np.isfinite(cur)]
    if ref_ok.size:
        cuts = np.unique(np.quantile(ref_ok, np.linspace(0, 1, bins + 1))[1:-1])
    else:
        cuts = np.array([])

    def shares(values: FloatArray, finite: FloatArray) -> FloatArray:
        counts = np.bincount(np.searchsorted(cuts, finite, side="right"), minlength=len(cuts) + 1)
        missing = values.size - finite.size
        return np.append(counts, missing).astype(np.float64) / values.size

    p = np.clip(shares(ref, ref_ok), PSI_EPS, None)
    q = np.clip(shares(cur, cur_ok), PSI_EPS, None)
    return float(np.sum((q - p) * np.log(q / p)))


def drift_level(value: float) -> str:
    if math.isnan(value):
        return "n/a"
    return "major" if value >= 0.25 else "moderate" if value >= 0.1 else "stable"


def feature_drift(
    reference: pd.DataFrame,
    current: pd.DataFrame,
    columns: Sequence[str],
    labels: Mapping[str, str],
) -> list[dict[str, Any]]:
    rows = []
    for c in columns:
        ref = reference[c].to_numpy(dtype=np.float64)
        cur = current[c].to_numpy(dtype=np.float64)
        value = psi(ref, cur)
        rows.append(
            {
                "feature": c,
                "label": labels.get(c, c),
                "psi": round(value, 5) if not math.isnan(value) else None,
                "level": drift_level(value),
                "ref_mean": _stat(np.nanmean, ref),
                "cur_mean": _stat(np.nanmean, cur),
                "ref_median": _stat(np.nanmedian, ref),
                "cur_median": _stat(np.nanmedian, cur),
                "ref_missing_share": round(float(np.isnan(ref).mean()), 5) if ref.size else None,
                "cur_missing_share": round(float(np.isnan(cur).mean()), 5) if cur.size else None,
            }
        )
    return sorted(rows, key=lambda r: -(r["psi"] or 0.0))


def _stat(fn: Any, values: FloatArray) -> float | None:
    finite = values[np.isfinite(values)]
    return round(float(fn(finite)), 6) if finite.size else None
