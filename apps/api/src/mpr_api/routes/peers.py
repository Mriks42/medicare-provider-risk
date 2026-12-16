"""Peer explorer: a specialty (and a state, or all states) -> distribution of one billing measure
in the latest scored year, its quantiles, how the risk tiers spread over it, and the outliers."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException

from mpr_api.auth import CurrentUser
from mpr_api.deps import fetch_all, fetch_one
from mpr_common.masking import mask_rows

router = APIRouter(prefix="/api/peers", tags=["peers"])

Measure = Literal["pay_per_bene", "services_per_bene", "pay_per_service", "payment_amount"]
MEASURES: dict[str, dict[str, str]] = {
    "pay_per_bene": {"label": "Medicare payment per beneficiary", "z": "pay_per_bene_z_spec_state"},
    "services_per_bene": {
        "label": "Services per beneficiary",
        "z": "services_per_bene_z_spec_state",
    },
    "pay_per_service": {
        "label": "Medicare payment per service",
        "z": "pay_per_service_z_spec_state",
    },
    "payment_amount": {"label": "Total Medicare payment", "z": "payment_amount_z_spec_state"},
}
BINS = 30


@router.get("/groups")
def groups(user: CurrentUser, specialty: str | None = None) -> list[dict[str, Any]]:
    """Specialty x state groups of the latest year (state 'ALL' = national), biggest first."""
    where = "where specialty = :specialty" if specialty else ""
    return fetch_all(
        "select data_year, specialty, state, providers, tier_high, tier_elevated "
        f"from serving.peer_groups {where} order by specialty, state = 'ALL' desc, providers desc",
        {"specialty": specialty} if specialty else {},
    )


@router.get("/distribution")
def distribution(
    user: CurrentUser, specialty: str, measure: Measure = "pay_per_bene", state: str = "ALL"
) -> dict[str, Any]:
    group = fetch_one(
        "select * from serving.peer_groups where specialty = :specialty and state = :state",
        {"specialty": specialty, "state": state},
    )
    if group is None:
        raise HTTPException(status_code=404, detail="No such peer group in the latest year")
    year = group["data_year"]
    m = measure  # validated by the Literal type: safe to place in SQL
    z = MEASURES[m]["z"]
    params: dict[str, Any] = {"year": year, "specialty": specialty}
    state_clause = ""
    if state != "ALL":
        state_clause = "and y.state = :state"
        params["state"] = state
    base = f"""
        select y.npi, y.{m} as value, y.{z} as z, r.tier, r.rank, r.percentile, r.n_scored,
               r.display_name, r.is_individual, r.entity_code, r.currently_excluded
        from serving.provider_years y
        join serving.provider_risk r on r.npi = y.npi and r.data_year = y.data_year
        where y.data_year = :year and y.specialty = :specialty {state_clause}
          and y.{m} is not null and y.{m} > 0
    """
    # Log-scale bins: billing measures are heavily skewed.
    histogram = fetch_all(
        f"""
        with g as ({base}),
        b as (select ln(min(value)) as lo, ln(max(value)) as hi from g)
        select least(width_bucket(ln(g.value), b.lo, b.hi + 1e-9, {BINS}), {BINS}) as bucket,
               exp(b.lo + (b.hi - b.lo) * (least(width_bucket(ln(g.value), b.lo, b.hi + 1e-9, {BINS}), {BINS}) - 1) / {BINS}) as bin_start,
               exp(b.lo + (b.hi - b.lo) * least(width_bucket(ln(g.value), b.lo, b.hi + 1e-9, {BINS}), {BINS}) / {BINS}) as bin_end,
               count(*) as providers,
               count(*) filter (where g.tier = 'high') as high,
               count(*) filter (where g.tier = 'elevated') as elevated
        from g, b
        group by 1, 2, 3
        order by 1
        """,
        params,
    )
    outliers = fetch_all(f"{base} order by y.{m} desc limit 25", params)
    quantiles = {q: group.get(f"{m}_{q}") for q in ("p25", "p50", "p75", "p90", "p99")}
    return {
        "data_year": year,
        "specialty": specialty,
        "state": state,
        "measure": m,
        "measure_label": MEASURES[m]["label"],
        "providers": group["providers"],
        "tier_high": group["tier_high"],
        "tier_elevated": group["tier_elevated"],
        "quantiles": quantiles,
        "histogram": histogram,
        "outliers": mask_rows(outliers),
    }
