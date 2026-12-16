"""Model page: the champion's test-year metrics vs the baseline, fairness, label definition and
limitations (from docs/MODEL_CARD.md)."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, HTTPException

from mpr_api.auth import CurrentUser
from mpr_api.deps import fetch_all

router = APIRouter(prefix="/api/model", tags=["model"])

LIMITATIONS = [
    'Only caught providers are labeled. "0" means not excluded for fraud within two years, not '
    '"did not commit fraud", so measured precision is a lower bound.',
    "LEIE lists only current exclusions. Reinstated people disappear; monthly supplements recover "
    "reinstatements only since January 2025.",
    "Very few positives (62 in the test year), so every metric has a wide confidence interval.",
    "The 2-year window misses slow cases: exclusions often come years after the conduct.",
    "Billing data lags 1-2 years: scores describe behavior that is up to two years old.",
    "Only about a quarter of fraud-related exclusions carry an NPI in LEIE; the rest can't create "
    "labels because name matching proved unreliable.",
    "Only Part B rendering providers with 11+ Medicare beneficiaries are in the data: no DME "
    "suppliers, pharmacies, hospitals or Part D prescribers.",
    "The model partly finds providers already in trouble: a sudden billing collapse is its "
    "strongest signal.",
    "Patient-mix features and state can act as proxies for poverty, race or region; fairness is "
    "re-checked with every model version.",
]


@router.get("")
def model(user: CurrentUser) -> dict[str, Any]:
    rows = fetch_all(
        # the champion is re-recorded on every scoring run, so the latest record is the champion
        "select * from serving.model_info order by recorded_at desc nulls last"
    )
    if not rows:
        raise HTTPException(status_code=404, detail="No model has been exported yet")
    champion = rows[0]
    report = champion.get("report")
    if isinstance(report, str):
        report = json.loads(report)
    champion["report"] = report or {}
    return {
        "model": champion,
        "versions": [
            {k: r[k] for k in ("model_version", "alias", "recorded_at", "test_year")} for r in rows
        ],
        "limitations": LIMITATIONS,
        "disclaimer": champion.get("disclaimer"),
    }
