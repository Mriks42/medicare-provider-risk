"""Privacy-safe demo mode (MASK_PROVIDER_NAMES=true) for screenshots and recorded demos.

The data is public, but a risk tier next to a real person's name in a screenshot reads like an
accusation. In demo mode every response replaces names, the shown NPI, city and ZIP with stable
pseudonyms ("Provider K7Q2M"). The NPI itself stays in links and URLs so the app keeps working:
this masks what people see, it is not an anonymization of the API.
"""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Iterable
from typing import Any

from mpr_common.settings import get_settings

_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I
NAME_FIELDS = ("display_name", "last_or_org_name", "first_name")


def pseudonym(npi: str, secret: str) -> str:
    digest = hmac.new(secret.encode(), npi.encode(), hashlib.sha256).digest()
    return "".join(_ALPHABET[b % len(_ALPHABET)] for b in digest[:5])


def enabled() -> bool:
    return get_settings().mask_provider_names


def mask_row(row: dict[str, Any]) -> dict[str, Any]:
    """Add npi_label; in demo mode also replace identifying fields."""
    npi = str(row.get("npi") or "")
    if not enabled():
        row["npi_label"] = f"NPI {npi}"
        return row
    code = pseudonym(npi, get_settings().jwt_secret or "demo")
    is_org = row.get("is_individual") is False or row.get("entity_code") == "O"
    label = f"{'Organization' if is_org else 'Provider'} {code}"
    for f in NAME_FIELDS:
        if f in row:
            row[f] = label if f == "display_name" else None
    if "credentials" in row:
        row["credentials"] = None
    for f in ("city", "zip5"):
        if f in row:
            row[f] = None
    row["npi_label"] = "NPI hidden"
    return row


def mask_rows(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    return [mask_row(r) for r in rows]


# "Ask the data" returns arbitrary columns: mask by column name.
HIDDEN = "hidden"
TABLE_NAME_COLUMNS = {"provider_name", "display_name", "business_name"}
TABLE_CLEARED_COLUMNS = {
    "last_name", "first_name", "middle_name", "last_or_org_name", "credentials",
    "city", "zip_code", "zip5",
}  # fmt: skip


def mask_table(columns: list[str], rows: list[list[Any]]) -> list[list[Any]]:
    """In demo mode, replace names, NPIs, cities and ZIPs in a result table by column name."""
    if not enabled():
        return rows
    secret = get_settings().jwt_secret or "demo"
    lower = [c.lower() for c in columns]
    npi_at = lower.index("npi") if "npi" in lower else None
    out = []
    for row in rows:
        row = list(row)
        key = str(row[npi_at]) if npi_at is not None else "|".join(map(str, row))
        code = pseudonym(key, secret)
        for i, name in enumerate(lower):
            if row[i] is None:
                continue
            if name in TABLE_NAME_COLUMNS:
                row[i] = f"Provider {code}"
            elif name in TABLE_CLEARED_COLUMNS:
                row[i] = HIDDEN  # not None: "blank" would read as missing data
            elif name == "npi":
                row[i] = f"hidden-{code}"
        out.append(row)
    return out
