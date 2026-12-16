"""Risk-list filters, shared by the API (the list page) and the worker (CSV export), so an export
holds exactly the rows the investigator was looking at."""

from __future__ import annotations

from typing import Any

EXPORT_COLUMNS = [
    "rank",
    "tier",
    "percentile",
    "npi",
    "display_name",
    "credentials",
    "specialty",
    "city",
    "state",
    "zip5",
    "top_reason",
    "total_payment_amount",
    "total_beneficiaries",
    "total_services",
    "prior_year_percentile",
    "currently_excluded",
    "excluded_on",
    "exclusion_type",
    "data_year",
    "model_version",
]


def list_filters(
    state: str | None = None,
    specialty: str | None = None,
    tier: str | None = None,
    q: str | None = None,
    excluded: bool | None = None,
) -> tuple[str, dict[str, Any]]:
    """WHERE clause (bound parameters only) for serving.provider_risk."""
    clauses: list[str] = []
    params: dict[str, Any] = {}
    if state:
        clauses.append("state = :state")
        params["state"] = state
    if specialty:
        clauses.append("specialty = :specialty")
        params["specialty"] = specialty
    if tier:
        clauses.append("tier = :tier")
        params["tier"] = tier
    if excluded is not None:
        clauses.append("currently_excluded = :excluded")
        params["excluded"] = excluded
    if q and q.strip():
        term = q.strip()
        if term.isdigit():
            clauses.append("npi like :npi_prefix")
            params["npi_prefix"] = f"{term}%"
        else:
            clauses.append("display_name ilike :name")
            params["name"] = f"%{term}%"
    return ("where " + " and ".join(clauses)) if clauses else "", params
