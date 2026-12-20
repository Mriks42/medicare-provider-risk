"""App-wide facts for the UI: what the scores are, the filter options, which features are on."""

from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter

from mpr_api.auth import CurrentUser
from mpr_api.deps import fetch_all, fetch_one
from mpr_api.routes.ai import live_ai_kinds

router = APIRouter(prefix="/api", tags=["meta"])

DISCLAIMER = "Prioritization for investigators, not a fraud verdict."
_CACHE: dict[str, tuple[float, Any]] = {}
TTL_SECONDS = 300  # serving tables change only when the pipeline exports


def _cached(key: str, loader: Any) -> Any:
    hit = _CACHE.get(key)
    if hit and time.monotonic() - hit[0] < TTL_SECONDS:
        return hit[1]
    value = loader()
    _CACHE[key] = (time.monotonic(), value)
    return value


def _meta() -> dict[str, Any]:
    # peer_groups (about 5,000 rows) already has every specialty x state of the latest year with
    # tier counts; scanning the 1.3 M-row risk list for this took over 3 seconds.
    groups = fetch_all(
        "select data_year, specialty, state, providers, tier_high, tier_elevated "
        "from serving.peer_groups"
    )
    national = [g for g in groups if g["state"] == "ALL"]
    run = fetch_one(
        "select model_version, scored_at, n_scored from serving.provider_risk where rank = 1 limit 1"
    )
    return {
        "data_year": max((g["data_year"] for g in groups), default=None),
        "model_version": (run or {}).get("model_version"),
        "scored_at": (run or {}).get("scored_at"),
        "n_scored": (run or {}).get("n_scored"),
        "tier_high": sum(g["tier_high"] or 0 for g in national),
        "tier_elevated": sum(g["tier_elevated"] or 0 for g in national),
        "states": sorted({g["state"] for g in groups if g["state"] != "ALL"}),
        "specialties": sorted(
            ({"specialty": g["specialty"], "providers": g["providers"]} for g in national),
            key=lambda g: g["specialty"],
        ),
    }


@router.get("/meta")
def meta(user: CurrentUser) -> dict[str, Any]:
    data = _cached("meta", _meta)
    return {
        **data,
        "disclaimer": DISCLAIMER,
        "tiers": [
            {"tier": "high", "label": "High", "rule": "top 1% by rank"},
            {"tier": "elevated", "label": "Elevated", "rule": "next 4% (top 5%)"},
            {"tier": "low", "label": "Low", "rule": "the remaining 95%"},
        ],
        # AI job kinds a live worker runs (it holds ANTHROPIC_API_KEY; the API never does).
        "ai_features": live_ai_kinds(),
    }
