"""Risk list and provider profile (serving.provider_risk, provider_years, provider_scores, peer_groups)."""

from __future__ import annotations

import json
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query

from mpr_api.auth import CurrentUser
from mpr_api.deps import fetch_all, fetch_one
from mpr_common.masking import mask_row, mask_rows
from mpr_common.risk_list import list_filters

router = APIRouter(prefix="/api/providers", tags=["providers"])

# Sortable columns (whitelist: these strings go into SQL) and their tie-breakers.
SORTS: dict[str, str] = {
    "rank": "rank",
    "percentile": "percentile",
    "payment": "total_payment_amount",
    "beneficiaries": "total_beneficiaries",
    "name": "display_name",
    "specialty": "specialty",
    "state": "state",
}
NOT_NULL_SORTS = {"rank", "percentile"}

LIST_COLUMNS = """
    npi, display_name, is_individual, entity_code, credentials, specialty, specialty_group, city,
    state, zip5, ruca_class, tier, rank, n_scored, percentile, prior_year_percentile, prior_year_tier,
    top_reason, total_payment_amount, total_beneficiaries, total_services, currently_excluded,
    excluded_on, exclusion_type, exclusion_fraud_related, data_year, model_version
"""


@router.get("")
def list_providers(
    user: CurrentUser,
    state: str | None = None,
    specialty: str | None = None,
    tier: Literal["high", "elevated", "low"] | None = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    excluded: bool | None = None,
    sort: Annotated[str, Query(pattern="^(" + "|".join(SORTS) + ")$")] = "rank",
    order: Literal["asc", "desc"] = "asc",
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> dict[str, Any]:
    where, params = list_filters(state, specialty, tier, q, excluded)
    column = SORTS[sort]
    # rank and percentile are never null: keep Postgres's default null order, so the (rank) and
    # (state|tier|specialty, rank) indexes give the first page without sorting 1.3M rows
    # (asc nulls first made every list request a full scan). Other columns: missing values last.
    order_by = f"{column} {order}" if column in NOT_NULL_SORTS else f"{column} {order} nulls last"
    total = fetch_one(f"select count(*) as n from serving.provider_risk {where}", params)
    rows = fetch_all(
        f"select {LIST_COLUMNS} from serving.provider_risk {where} "
        f"order by {order_by}, rank asc, npi asc limit :limit offset :offset",
        {**params, "limit": page_size, "offset": (page - 1) * page_size},
    )
    return {
        "total": int(total["n"]) if total else 0,
        "page": page,
        "page_size": page_size,
        "items": mask_rows(rows),
    }


def _parse_reasons(value: Any) -> list[dict[str, Any]]:
    if value is None:
        return []
    if isinstance(value, str):
        value = json.loads(value)
    return list(value)


@router.get("/{npi}")
def provider_profile(npi: str, user: CurrentUser) -> dict[str, Any]:
    if not npi.isdigit() or len(npi) != 10:
        raise HTTPException(status_code=422, detail="An NPI has 10 digits")
    risk = fetch_one("select * from serving.provider_risk where npi = :npi", {"npi": npi})
    years = fetch_all(
        "select * from serving.provider_years where npi = :npi order by data_year", {"npi": npi}
    )
    if risk is None and not years:
        raise HTTPException(status_code=404, detail="No provider with this NPI in the scored data")
    history = fetch_all(
        "select data_year, model_version, score_run_id, rank, n_scored, percentile, tier, "
        "scored_at from serving.provider_scores where npi = :npi "
        "order by model_version, data_year",
        {"npi": npi},
    )
    latest = years[-1] if years else {}
    specialty = (risk or latest).get("specialty")
    state = (risk or latest).get("state")
    year = (risk or latest).get("data_year")
    peers = fetch_all(
        "select * from serving.peer_groups where data_year = :year and specialty = :specialty "
        "and state in (:state, 'ALL') order by state = 'ALL'",
        {"year": year, "specialty": specialty, "state": state},
    )
    if risk is not None:
        risk["reasons"] = _parse_reasons(risk.get("reasons"))
        risk = mask_row(risk)
    identity = mask_row(
        {
            "npi": npi,
            "display_name": (risk or {}).get("display_name"),
            "is_individual": (risk or {}).get("is_individual"),
        }
    )
    return {
        "npi": npi,
        "npi_label": identity["npi_label"],
        "risk": risk,
        "years": years,
        "history": history,
        "peers": {p["state"]: p for p in peers},
        "disclaimer": "Prioritization for investigators, not a fraud verdict.",
    }
