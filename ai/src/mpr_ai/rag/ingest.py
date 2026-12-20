"""Guidance documents: discover -> archive the originals in the lake -> extract -> chunk -> embed.

    raw/guidance_docs/<doc_id>/<original file>   the document as OIG serves it (kept for good)
    raw/guidance_docs/<doc_id>/meta.json          URL, title, collection, publication date, sha256

Archiving is idempotent: a document whose meta.json exists is not downloaded again (OIG documents
don't change after publication; refresh=True re-downloads). Chunks and vectors are rebuilt only
for documents whose checksum, chunker version or embedding model changed (the caller compares
with what Snowflake holds).
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from urllib.parse import unquote, urlparse

import httpx
import numpy as np

from mpr_ai.embeddings import Embedder
from mpr_ai.rag import sources
from mpr_ai.rag.chunk import Chunk, chunk_pages
from mpr_ai.rag.extract import extract, first_date
from mpr_common import http
from mpr_common.storage import Storage

log = logging.getLogger(__name__)

PREFIX = "raw/guidance_docs"
# Bump when chunking or extraction changes, so stored passages are rebuilt.
CHUNKER_VERSION = "2026-12-19.1"


@dataclass
class ArchivedDoc:
    doc_id: str
    url: str
    title: str
    collection: str
    published: str | None
    catalog_url: str
    key: str
    sha256: str
    bytes: int
    content_type: str
    downloaded_at: str
    is_pdf: bool
    published_source: str = "catalog"

    @classmethod
    def from_json(cls, text: str) -> ArchivedDoc:
        return cls(**json.loads(text))


@dataclass
class ProcessedDoc:
    doc: ArchivedDoc
    pages: int
    chunks: list[Chunk] = field(default_factory=list)
    vectors: np.ndarray | None = None

    @property
    def words(self) -> int:
        return sum(c.words for c in self.chunks)


def discover(client: httpx.Client) -> list[sources.DocRef]:
    """Every guidance document listed on OIG's catalog pages today."""
    refs: list[sources.DocRef] = []
    for catalog, url in sources.CATALOG_PAGES.items():
        page = http.get(client, url).text
        docs, landings = sources.parse_catalog(page, catalog, url)
        refs.extend(docs)
        dates = sources.landing_dates(page)
        for landing in landings:
            landing_page = http.get(client, landing).text
            published = dates.get(landing.rstrip("/") + "/")
            refs.extend(sources.parse_landing(landing_page, landing, published))
    return sources.dedupe(refs)


def _filename(ref: sources.DocRef) -> str:
    name = unquote(urlparse(ref.url).path.rstrip("/").rsplit("/", 1)[-1])
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("_")[:120]
    if not name or "." not in name:
        name = (name or "page") + ".html"
    return name


def meta_key(doc_id: str) -> str:
    return f"{PREFIX}/{doc_id}/meta.json"


def archive(
    client: httpx.Client, store: Storage, ref: sources.DocRef, *, refresh: bool = False
) -> tuple[ArchivedDoc, bool]:
    """Store the original and its meta.json. Returns the record and whether it was downloaded."""
    mkey = meta_key(ref.doc_id)
    if not refresh and store.exists(mkey):
        doc = ArchivedDoc.from_json(store.read_bytes(mkey).decode())
        # the catalog may have corrected a title or date: keep the record current
        doc.title, doc.published, doc.collection = ref.title, ref.published, ref.collection
        doc.published_source = "catalog"
        return doc, False
    resp = http.get(client, ref.url)
    data = resp.content
    content_type = resp.headers.get("content-type", "").split(";")[0].strip()
    is_pdf = data[:5] == b"%PDF-" or content_type == "application/pdf"
    key = f"{PREFIX}/{ref.doc_id}/{_filename(ref)}"
    store.write_bytes(key, data, content_type or None)
    doc = ArchivedDoc(
        doc_id=ref.doc_id,
        url=ref.url,
        title=ref.title,
        collection=ref.collection,
        published=ref.published,
        catalog_url=ref.catalog_url,
        key=key,
        sha256=hashlib.sha256(data).hexdigest(),
        bytes=len(data),
        content_type=content_type,
        downloaded_at=datetime.now(UTC).isoformat(timespec="seconds"),
        is_pdf=is_pdf,
    )
    store.write_bytes(mkey, json.dumps(asdict(doc), indent=2).encode(), "application/json")
    return doc, True


def process(store: Storage, doc: ArchivedDoc) -> ProcessedDoc:
    pages = extract(store.read_bytes(doc.key), is_pdf=doc.is_pdf)
    if not doc.published and pages:
        # no date on the catalog (archived guidance, exclusion pages): the document's own
        published = first_date(pages[0][1])
        if published:
            doc.published, doc.published_source = published, "document text"
    return ProcessedDoc(doc, pages=len(pages), chunks=chunk_pages(pages))


def embedding_text(title: str, chunk: Chunk) -> str:
    """What gets embedded: the title gives a short passage its context."""
    return f"{title}\n{chunk.text}"


def embed(embedder: Embedder, docs: list[ProcessedDoc]) -> None:
    texts = [embedding_text(d.doc.title, c) for d in docs for c in d.chunks]
    vectors = embedder.embed(texts)
    i = 0
    for d in docs:
        d.vectors = vectors[i : i + len(d.chunks)]
        i += len(d.chunks)


def chunk_id(doc_id: str, ord_: int) -> str:
    return f"{doc_id}#{ord_:04d}"
