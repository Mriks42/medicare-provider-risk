"""Turn provider-year feature values into plain-English sentences, using dbt/seeds/feature_catalog.csv.

The catalog is the single source of truth: dbt loads it as a seed (documented and tested against
the feature table), and this module reads the same CSV. Templates use these fields:

  {value}      the value, formatted by the feature's format
  {abs}        the absolute value (for z-scores and changes)
  {direction}  above/below (z-scores) or up/down (changes)
  {specialty}  {state}  {year}   context from the same row

A missing value gives no sentence: the app shows nothing rather than a misleading one.
"""

from __future__ import annotations

import csv
import math
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_CATALOG = Path(__file__).resolve().parents[3] / "dbt" / "seeds" / "feature_catalog.csv"
PEER_FORMATS = {"z"}


@dataclass(frozen=True)
class FeatureSpec:
    feature: str
    group: str
    label: str
    format: str
    sentence: str
    description: str


def load_catalog(path: str | Path | None = None) -> dict[str, FeatureSpec]:
    source = Path(path or os.environ.get("MPR_FEATURE_CATALOG") or DEFAULT_CATALOG)
    with source.open(newline="") as f:
        return {
            row["feature"]: FeatureSpec(
                feature=row["feature"],
                group=row["feature_group"],
                label=row["label"],
                format=row["format"],
                sentence=row["sentence"],
                description=row["description"],
            )
            for row in csv.DictReader(f)
        }


def _missing(value: Any) -> bool:
    return value is None or (isinstance(value, float) and math.isnan(value))


def ordinal(n: int) -> str:
    """1 -> 1st, 2 -> 2nd, 11 -> 11th, 97 -> 97th."""
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _money(v: float) -> str:
    return f"${v:,.2f}" if abs(v) < 10 else f"${v:,.0f}"


def format_value(fmt: str, value: Any) -> dict[str, str]:
    """Fields for a template: value, and abs/direction where they make sense."""
    if fmt == "text":
        return {"value": str(value)}
    if fmt == "flag":
        return {"value": "yes" if bool(value) else "no"}
    v = float(value)
    if fmt == "money":
        return {"value": _money(v)}
    if fmt == "count":
        return {"value": f"{v:,.0f}"}
    if fmt == "ratio":
        return {"value": f"{v:,.1f}"}
    if fmt == "number":
        return {"value": f"{v:,.2f}" if abs(v) < 10 else f"{v:,.0f}"}
    if fmt == "share":
        return {"value": f"{v:.0%}"}
    if fmt == "pct":
        return {"value": f"{v:.0f}%"}
    if fmt == "pctl":
        return {"value": ordinal(round(v * 100))}
    if fmt == "change":
        return {
            "value": f"{v:+.0%}",
            "abs": f"{abs(v):.0%}",
            "direction": "up" if v >= 0 else "down",
        }
    if fmt == "z":
        return {
            "value": f"{v:+.1f}",
            "abs": f"{abs(v):.1f}",
            "direction": "above" if v >= 0 else "below",
        }
    raise ValueError(f"unknown format {fmt!r}")


def render(spec: FeatureSpec, row: Mapping[str, Any]) -> str | None:
    value = row.get(spec.feature)
    if _missing(value):
        return None
    fields = {
        "specialty": row.get("specialty") or "same-specialty",
        "state": row.get("state") or "the same state",
        "year": row.get("data_year") or "this year",
        **format_value(spec.format, value),
    }
    return spec.sentence.format(**fields)


def describe(
    row: Mapping[str, Any], catalog: Mapping[str, FeatureSpec], features: Sequence[str]
) -> list[str]:
    """Sentences for the given features, in order, skipping missing values."""
    out = [render(catalog[f], row) for f in features]
    return [s for s in out if s]


def notable_peer_comparisons(
    row: Mapping[str, Any],
    catalog: Mapping[str, FeatureSpec],
    top_n: int = 4,
    min_abs_z: float = 1.5,
) -> list[str]:
    """The provider's most unusual peer comparisons (largest |z|), state-level first.

    For each measure the specialty x state z-score is used when available, otherwise the national
    one. This is a readable summary of the features, not a model explanation (SHAP comes in M4).
    """
    best: dict[str, tuple[float, str]] = {}
    for name, spec in catalog.items():
        if spec.format not in PEER_FORMATS or _missing(row.get(name)):
            continue
        measure = name.removesuffix("_z_spec_state").removesuffix("_z_spec")
        z = float(row[name])
        state_level = name.endswith("_z_spec_state")
        current = best.get(measure)
        if current is None or (state_level and not current[1].endswith("_z_spec_state")):
            best[measure] = (z, name)
    ranked = sorted(best.values(), key=lambda t: -abs(t[0]))
    picked = [name for z, name in ranked if abs(z) >= min_abs_z][:top_n]
    return describe(row, catalog, picked)
