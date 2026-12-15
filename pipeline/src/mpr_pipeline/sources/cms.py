"""CMS 'Medicare Physician & Other Practitioners - by Provider' discovery via the data.cms.gov DCAT catalog."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

import httpx

from mpr_common import http

CATALOG_URL = "https://data.cms.gov/data.json"
STATS_URL = "https://data.cms.gov/data-api/v1/dataset/{dataset_id}/data/stats"

TITLE_RE = re.compile(
    r"^Medicare Physician & Other Practitioners - by Provider : (?P<label>\S+)\s*$"
)
DATASET_ID_RE = re.compile(r"/dataset/([0-9a-fA-F-]{36})/")


@dataclass(frozen=True)
class CmsRelease:
    year: int
    label: str  # the date in the catalog title, e.g. 2024-12-01
    modified: str  # catalog `modified` date, used as the release id
    csv_url: str
    api_dataset_id: str | None
    dictionary_url: str | None
    landing_page: str | None


def _year_from_temporal(temporal: Any) -> int | None:
    if isinstance(temporal, list) and temporal:
        start = temporal[0].get("startDate", "") if isinstance(temporal[0], dict) else ""
    elif isinstance(temporal, str):
        start = temporal.split("/")[0]
    else:
        start = ""
    return int(start[:4]) if start[:4].isdigit() else None


def parse_catalog(catalog: dict[str, Any]) -> list[CmsRelease]:
    """Return one release per data year (the most recently modified if a year appears twice)."""
    by_year: dict[int, CmsRelease] = {}
    for ds in catalog.get("dataset", []):
        m = TITLE_RE.match(ds.get("title", ""))
        if not m:
            continue
        year = _year_from_temporal(ds.get("temporal"))
        if year is None:
            continue
        csv_url = None
        dataset_id = None
        for dist in ds.get("distribution", []):
            fmt = (dist.get("format") or "").upper()
            url = dist.get("downloadURL") or dist.get("accessURL") or ""
            if fmt == "CSV" or dist.get("mediaType") == "text/csv":
                csv_url = csv_url or url
            elif fmt == "API" and dataset_id is None:
                found = DATASET_ID_RE.search(url)
                dataset_id = found.group(1) if found else None
        if not csv_url:
            continue
        described = ds.get("describedBy")
        landing = ds.get("landingPage")
        release = CmsRelease(
            year=year,
            label=m.group("label"),
            modified=str(ds.get("modified", ""))[:10],
            csv_url=csv_url,
            api_dataset_id=dataset_id,
            dictionary_url=described.get("downloadURL") if isinstance(described, dict) else None,
            landing_page=landing.get("accessURL") if isinstance(landing, dict) else landing,
        )
        current = by_year.get(year)
        if current is None or release.modified > current.modified:
            by_year[year] = release
    return [by_year[y] for y in sorted(by_year)]


def fetch_catalog(client: httpx.Client) -> dict[str, Any]:
    return http.get(client, CATALOG_URL).json()


def expected_rows(client: httpx.Client, dataset_id: str | None) -> int | None:
    """Row count published by the CMS data API for a dataset, or None if unavailable."""
    if not dataset_id:
        return None
    try:
        stats = http.get(client, STATS_URL.format(dataset_id=dataset_id)).json()
    except httpx.HTTPError:
        return None
    value = stats.get("total_rows", stats.get("found_rows"))
    return int(value) if value is not None else None
