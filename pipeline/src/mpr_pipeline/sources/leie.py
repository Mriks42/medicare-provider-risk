"""OIG LEIE discovery from the official downloads page."""

from __future__ import annotations

import calendar
import html as html_lib
import re
from dataclasses import dataclass, field
from datetime import date
from urllib.parse import urljoin

import httpx

from mpr_common import http

LEIE_PAGE_URL = "https://oig.hhs.gov/exclusions/exclusions_list.asp"

LINK_RE = re.compile(r'<a\s[^>]*href="([^"]+)"[^>]*>(.*?)</a>', re.IGNORECASE | re.DOTALL)
SUPPLEMENT_RE = re.compile(r"/downloadables/(\d{4})/(\d{2})(\d{2})(excl|rein)\.csv$", re.IGNORECASE)
LABEL_RE = re.compile(r"\b(\d{2})-(\d{4})\b")


@dataclass(frozen=True)
class Supplement:
    month: str  # YYYY-MM
    kind: str  # excl | rein
    url: str


@dataclass
class LeiePage:
    updated_url: str
    updated_label: (
        str | None
    )  # e.g. "11-2026": the file holds actions through the end of that month
    layout_url: str | None
    supplements: list[Supplement] = field(default_factory=list)

    @property
    def covers_through(self) -> str | None:
        if not self.updated_label:
            return None
        month, year = (int(x) for x in self.updated_label.split("-"))
        return date(year, month, calendar.monthrange(year, month)[1]).isoformat()


def _text(fragment: str) -> str:
    return " ".join(html_lib.unescape(re.sub(r"<[^>]+>", " ", fragment)).split())


def parse_leie_page(page_html: str, base_url: str = LEIE_PAGE_URL) -> LeiePage:
    updated_url: str | None = None
    updated_label: str | None = None
    layout_url: str | None = None
    supplements: dict[tuple[str, str], Supplement] = {}

    for href, inner in LINK_RE.findall(page_html):
        url = urljoin(base_url, html_lib.unescape(href))
        text = _text(inner)
        path = url.split("?")[0]
        if path.lower().endswith("/downloadables/updated.csv"):
            updated_url = url
            label = LABEL_RE.search(text)
            if label and updated_label is None:
                updated_label = f"{label.group(1)}-{label.group(2)}"
        elif path.lower().endswith("leie_record_layout.pdf"):
            layout_url = layout_url or url
        else:
            m = SUPPLEMENT_RE.search(path)
            if m:
                _, yy, mm, kind = m.groups()
                month = f"20{yy}-{mm}"
                supplements[(month, kind.lower())] = Supplement(month, kind.lower(), url)

    if not updated_url:
        raise ValueError("UPDATED.csv link not found on the LEIE downloads page")
    return LeiePage(
        updated_url=updated_url,
        updated_label=updated_label,
        layout_url=layout_url,
        supplements=sorted(supplements.values(), key=lambda s: (s.month, s.kind)),
    )


def fetch_leie_page(client: httpx.Client) -> LeiePage:
    return parse_leie_page(http.get(client, LEIE_PAGE_URL).text)
