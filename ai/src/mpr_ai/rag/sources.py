"""Discover the guidance documents for RAG from OIG's own catalog pages, at run time.

Catalog pages (official, oig.hhs.gov):
  compliance/alerts/                 Special Fraud Alerts, Special Advisory Bulletins, other guidance
  compliance/compliance-guidance/    General and industry-segment compliance program guidance
  exclusions/special-advisory-bulletin-and-other-guidance/   exclusion guidance

Each page lists documents under <h3 id="MM-DD-YYYY"> date headings inside <h2> sections, so every
document gets its publication date from the page itself. Landing pages for the newer guidance
(GCPG, the industry-segment ICPGs) link a "complete guidance" PDF; discovery follows them one level.
Only oig.hhs.gov documents are kept: videos, news releases and other sites are skipped.
"""

from __future__ import annotations

import html as html_lib
import re
from dataclasses import dataclass
from datetime import date
from urllib.parse import urldefrag, urljoin, urlparse

OIG = "https://oig.hhs.gov"
CATALOG_PAGES: dict[str, str] = {
    "alerts": f"{OIG}/compliance/alerts/",
    "compliance-guidance": f"{OIG}/compliance/compliance-guidance/",
    "exclusion-guidance": f"{OIG}/exclusions/special-advisory-bulletin-and-other-guidance/",
}

# <h2 id=...>, <h3 id="07-20-2022">, <a href=...>...</a>, in document order
TOKEN_RE = re.compile(
    r"<h2(?P<h2attrs>[^>]*)>(?P<h2>.*?)</h2>"
    r"|<h3(?P<h3attrs>[^>]*)>"
    r'|<a\s[^>]*?href="(?P<href>[^"]+)"[^>]*>(?P<text>.*?)</a>',
    re.IGNORECASE | re.DOTALL,
)
ID_ATTR_RE = re.compile(r'\bid="([^"]*)"', re.IGNORECASE)
DATE_ID_RE = re.compile(r"^(\d{2})-(\d{2})-(\d{4})$")
DOC_PATH_RE = re.compile(r"^/documents/(?P<coll>[a-z0-9-]+)/(?P<num>\d+)/", re.IGNORECASE)
# HTML guidance pages that are documents themselves (not catalogs)
HTML_DOC_PREFIXES = (
    "/compliance/alerts/other-guidance/",
    "/exclusions/special-advisory-bulletin-and-other-guidance/",
)
# Landing pages whose "complete guidance" PDF is the document
LANDING_RE = re.compile(r"^/compliance/(general-compliance-program-guidance|[a-z-]+-icpg)/?$")
SKIP_PATH_PARTS = ("/newsroom/", "/reports-and-publications/")

SECTION_COLLECTION = {
    "special-fraud-alerts": "special-fraud-alert",
    "special-advisory-bulletins": "special-advisory-bulletin",
    "medicare-bulletins": "special-advisory-bulletin",
    "other-guidance": "other-guidance",
}


@dataclass(frozen=True)
class DocRef:
    doc_id: str
    url: str
    title: str
    collection: str
    published: str | None  # YYYY-MM-DD from the catalog's date heading
    catalog_url: str

    @property
    def is_pdf(self) -> bool:
        return urlparse(self.url).path.lower().endswith(".pdf")


def _text(fragment: str) -> str:
    return " ".join(html_lib.unescape(re.sub(r"<[^>]+>", " ", fragment)).split())


def _attr_id(attrs: str | None) -> str:
    m = ID_ATTR_RE.search(attrs or "")
    return m.group(1).strip() if m else ""


def _main(page_html: str) -> str:
    m = re.search(r"<main\b.*?</main>", page_html, re.IGNORECASE | re.DOTALL)
    return m.group(0) if m else page_html


def doc_id_for(url: str) -> str:
    """Stable, readable id: documents/<collection>/<number>/... -> <collection>-<number>;
    HTML guidance pages -> their last path segment."""
    path = urlparse(url).path
    m = DOC_PATH_RE.match(path)
    if m:
        return f"{m.group('coll').lower()}-{m.group('num')}"
    slug = path.rstrip("/").rsplit("/", 1)[-1].lower()
    return re.sub(r"[^a-z0-9]+", "-", slug).strip("-")[:80]


def _is_oig(url: str) -> bool:
    return urlparse(url).netloc.lower() in ("oig.hhs.gov", "www.oig.hhs.gov")


def classify(url: str) -> str | None:
    """'document' (PDF/HTML under /documents/), 'page' (an HTML guidance page), 'landing'
    (links to a complete-guidance PDF), or None (not a guidance document)."""
    if not _is_oig(url):
        return None
    path = urlparse(url).path
    if any(part in path for part in SKIP_PATH_PARTS):
        return None
    if DOC_PATH_RE.match(path):
        return "document"
    if LANDING_RE.match(path):
        return "landing"
    for prefix in HTML_DOC_PREFIXES:
        if path.startswith(prefix) and len(path.rstrip("/")) > len(prefix.rstrip("/")):
            return "page"
    return None


def parse_catalog(page_html: str, catalog: str, base_url: str) -> tuple[list[DocRef], list[str]]:
    """Documents on one catalog page, and the landing pages it links (to follow one level)."""
    docs: dict[str, DocRef] = {}
    landings: list[str] = []
    section = catalog
    published: str | None = None
    for m in TOKEN_RE.finditer(_main(page_html)):
        if m.group("h2") is not None:
            section = (_attr_id(m.group("h2attrs")) or _text(m.group("h2"))).lower() or section
            published = None  # a new section starts its own date headings (or has none)
            continue
        if m.group("h3attrs") is not None:
            d = DATE_ID_RE.match(_attr_id(m.group("h3attrs")))
            if d:
                mm, dd, yyyy = d.groups()
                published = date(int(yyyy), int(mm), int(dd)).isoformat()
            continue
        href, text = m.group("href"), _text(m.group("text") or "")
        if href.startswith("#") or not text:
            continue
        url, _ = urldefrag(urljoin(base_url, html_lib.unescape(href)))
        kind = classify(url)
        if kind == "landing":
            if url not in landings:
                landings.append(url)
            continue
        if kind is None or url in docs:
            continue
        collection = _collection(catalog, section, url)
        docs[url] = DocRef(doc_id_for(url), url, text, collection, published, base_url)
    return list(docs.values()), landings


def parse_landing(page_html: str, base_url: str, published: str | None = None) -> list[DocRef]:
    """A guidance landing page: its 'complete guidance' PDF (the first /documents/ PDF link)."""
    main = _main(page_html)
    title_m = re.search(r"<h1[^>]*>(.*?)</h1>", main, re.IGNORECASE | re.DOTALL)
    title = _text(title_m.group(1)) if title_m else base_url
    for m in TOKEN_RE.finditer(main):
        href = m.group("href")
        if not href:
            continue
        url, _ = urldefrag(urljoin(base_url, html_lib.unescape(href)))
        if classify(url) == "document" and urlparse(url).path.lower().endswith(".pdf"):
            return [DocRef(doc_id_for(url), url, title, "compliance-guidance", published, base_url)]
    return []


def _collection(catalog: str, section: str, url: str) -> str:
    if catalog == "alerts":
        for key, coll in SECTION_COLLECTION.items():
            if key in section:
                return coll
        return "other-guidance"
    if catalog == "exclusion-guidance":
        return "exclusion-guidance"
    return "compliance-guidance"


def landing_dates(page_html: str) -> dict[str, str]:
    """On the compliance-guidance catalog the landing links sit under date headings too."""
    out: dict[str, str] = {}
    published: str | None = None
    for m in TOKEN_RE.finditer(_main(page_html)):
        if m.group("h3attrs") is not None:
            d = DATE_ID_RE.match(_attr_id(m.group("h3attrs")))
            if d:
                mm, dd, yyyy = d.groups()
                published = date(int(yyyy), int(mm), int(dd)).isoformat()
            continue
        href = m.group("href")
        if href and published:
            url, _ = urldefrag(urljoin(OIG, html_lib.unescape(href)))
            if classify(url) == "landing":
                out.setdefault(url.rstrip("/") + "/", published)
    return out


def dedupe(refs: list[DocRef]) -> list[DocRef]:
    """One entry per document id (the same PDF is often listed twice); the first listing wins."""
    seen: dict[str, DocRef] = {}
    for r in refs:
        seen.setdefault(r.doc_id, r)
    return list(seen.values())
