"""Text out of the guidance originals: PDF page by page (pypdf), HTML from the page's main content.

Returns a list of (page_number, text). HTML has one "page" (None). Scanned PDFs without a text
layer come back empty and are reported, not OCRed.
"""

from __future__ import annotations

import io
import re

Page = tuple[int | None, str]

HYPHEN_BREAK_RE = re.compile(r"(\w)-\n(\w)")
SPACES_RE = re.compile(r"[ \t ]+")


def clean(text: str) -> str:
    """Join words hyphenated across lines, normalize spaces, keep paragraph breaks."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("­", "")
    text = HYPHEN_BREAK_RE.sub(r"\1\2", text)
    text = SPACES_RE.sub(" ", text)
    lines = [ln.strip() for ln in text.split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def pdf_pages(data: bytes) -> list[Page]:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    pages: list[Page] = []
    for i, page in enumerate(reader.pages, start=1):
        try:
            text = page.extract_text() or ""
        except Exception:  # a broken page shouldn't lose the document
            text = ""
        text = clean(text)
        if text:
            pages.append((i, text))
    return pages


def html_pages(data: bytes) -> list[Page]:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(data, "html.parser")
    for tag in soup(["script", "style", "nav", "header", "footer", "noscript", "form"]):
        tag.decompose()
    root = soup.find("main") or soup.find("article") or soup.body or soup
    # Drop site chrome that sits inside <main> on oig.hhs.gov (breadcrumbs, share links).
    for tag in root.select(".usa-breadcrumb, .usa-sidenav, .social-share, .usa-footer"):
        tag.decompose()
    # Old OIG pages leave <p> unclosed, which html.parser nests: mark every block boundary as a
    # paragraph break and take all the text, instead of walking "leaf" elements.
    for el in root.find_all(BLOCK_TAGS):
        el.insert_before("\n\n")
        el.insert_after("\n\n")
    text = clean(root.get_text(" "))
    return [(None, text)] if text else []


BLOCK_TAGS = [
    "p", "br", "li", "div", "tr", "table", "pre", "blockquote",
    "h1", "h2", "h3", "h4", "h5", "h6",
]  # fmt: skip
MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"
DATE_RE = re.compile(rf"\b({MONTHS})\s+(\d{{1,2}}),\s+((?:19|20)\d\d)\b")


def first_date(text: str, within: int = 4000) -> str | None:
    """The first 'Month D, YYYY' in the opening text: the issue date of letters and notices,
    used only when the catalog lists no date."""
    from datetime import datetime

    m = DATE_RE.search(text[:within])
    if not m:
        return None
    try:
        return (
            datetime.strptime(f"{m.group(1)} {m.group(2)} {m.group(3)}", "%B %d %Y")
            .date()
            .isoformat()
        )
    except ValueError:
        return None


def extract(data: bytes, *, is_pdf: bool) -> list[Page]:
    if is_pdf or data[:5] == b"%PDF-":
        return pdf_pages(data)
    return html_pages(data)
