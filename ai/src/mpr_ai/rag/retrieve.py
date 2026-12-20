"""Guidance retrieval: nearest passages by cosine similarity, at most PER_DOC per document.

Production searches Postgres (pgvector, serving.guidance_chunks). The evaluation can search an
in-memory matrix of the same vectors. Both rank with `diversify`, so the eval measures exactly
what briefs get: the top K passages after the per-document cap (one long guide can't crowd out
everything else).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from sqlalchemy import Engine, text

from mpr_ai.embeddings import Embedder, to_pgvector, top_k

K = 5
PER_DOC = 2
FETCH = 40  # nearest passages fetched before the per-document cap


@dataclass
class Passage:
    chunk_id: str
    doc_id: str
    title: str
    url: str
    published: str | None
    collection: str
    page: int | None
    text: str
    score: float
    pid: str = ""  # P1, P2, ... in the order shown to the LLM

    @property
    def link(self) -> str:
        """The original document, at the passage's page for PDFs."""
        return (
            f"{self.url}#page={self.page}" if self.page and ".pdf" in self.url.lower() else self.url
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.pid,
            "chunk_id": self.chunk_id,
            "doc_id": self.doc_id,
            "title": self.title,
            "url": self.url,
            "link": self.link,
            "published": self.published,
            "collection": self.collection,
            "page": self.page,
            "text": self.text,
            "score": round(self.score, 4),
        }


def diversify(ranked: Sequence[Passage], k: int = K, per_doc: int = PER_DOC) -> list[Passage]:
    out: list[Passage] = []
    counts: dict[str, int] = {}
    for p in ranked:
        if counts.get(p.doc_id, 0) >= per_doc:
            continue
        counts[p.doc_id] = counts.get(p.doc_id, 0) + 1
        out.append(p)
        if len(out) == k:
            break
    for i, p in enumerate(out, start=1):
        p.pid = f"P{i}"
    return out


SEARCH_SQL = text(
    """
    select c.chunk_id, c.doc_id, c.page, c.text, d.title, d.url, d.published_on, d.collection,
           1 - (c.embedding <=> cast(:q as vector)) as score
    from serving.guidance_chunks c
    join serving.guidance_docs d on d.doc_id = c.doc_id
    order by c.embedding <=> cast(:q as vector)
    limit :fetch
    """
)


class GuidanceUnavailable(RuntimeError):
    pass


def index_info(engine: Engine) -> dict[str, Any] | None:
    """Embedding model and size of the guidance index in Postgres, or None if absent."""
    with engine.connect() as conn:
        exists = conn.execute(text("select to_regclass('serving.guidance_chunks')")).scalar()
        if not exists:
            return None
        row = conn.execute(
            text(
                "select min(c.embedding_model) as model, count(distinct c.embedding_model) as models, "
                "count(*) as chunks from serving.guidance_docs d "
                "join serving.guidance_chunks c on c.doc_id = d.doc_id"
            )
        ).first()
    if row is None or not row.chunks:
        return None
    return {"model": row.model, "models": int(row.models), "chunks": int(row.chunks)}


def search(
    engine: Engine,
    embedder: Embedder,
    query: str,
    *,
    k: int = K,
    per_doc: int = PER_DOC,
    fetch: int = FETCH,
) -> list[Passage]:
    vec = to_pgvector(embedder.embed([query], query=True)[0])
    with engine.connect() as conn:
        rows = conn.execute(SEARCH_SQL, {"q": vec, "fetch": fetch}).all()
    ranked = [
        Passage(
            chunk_id=r.chunk_id,
            doc_id=r.doc_id,
            title=r.title,
            url=r.url,
            published=r.published_on.isoformat() if r.published_on else None,
            collection=r.collection,
            page=int(r.page) if r.page is not None else None,
            text=r.text,
            score=float(r.score),
        )
        for r in rows
    ]
    return diversify(ranked, k, per_doc)


@dataclass
class MemoryIndex:
    """The same search over an in-memory matrix (evaluation, model comparison)."""

    passages: list[Passage]
    matrix: np.ndarray
    model: str = ""
    meta: dict[str, Any] = field(default_factory=dict)

    def search(
        self, embedder: Embedder, query: str, *, k: int = K, per_doc: int = PER_DOC
    ) -> list[Passage]:
        q = embedder.embed([query], query=True)[0]
        hits = top_k(q, self.matrix, FETCH)
        ranked = []
        for i, score in hits:
            p = self.passages[i]
            ranked.append(Passage(**{**p.__dict__, "score": score, "pid": ""}))
        return diversify(ranked, k, per_doc)
