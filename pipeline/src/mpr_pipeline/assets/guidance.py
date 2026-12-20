"""OIG guidance documents for RAG (M7): catalog discovery -> lake archive -> passages + vectors.

guidance_docs_table     MPR.CLEAN.GUIDANCE_DOCS: one row per document listed on OIG's catalog
                        pages today (title, collection, publication date, URL, checksum, counts)
guidance_chunks_table   MPR.CLEAN.GUIDANCE_CHUNKS: passages with a VECTOR(FLOAT, 384) embedding,
                        the source of record. dbt copies both to SERVING; the export carries
                        them to Postgres, where pgvector serves the worker's searches.

Idempotent: originals already archived are not downloaded again, and passages are rebuilt only
for documents whose checksum, chunker version or embedding model changed. A document OIG stops
listing drops out of both tables (its original stays in the lake).
"""

from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import dagster as dg
from dagster_snowflake import SnowflakeResource

from mpr_ai.embeddings import DIM, get_embedder, to_pgvector
from mpr_ai.rag import ingest
from mpr_common.http import make_client
from mpr_common.settings import get_settings
from mpr_pipeline.assets.loading import markdown_table
from mpr_pipeline.resources import StorageResource
from mpr_pipeline.snowflake_load import sql_literal
from mpr_pipeline.snowflake_write import replace_table, write_rows

DOCS_TABLE = "MPR.CLEAN.GUIDANCE_DOCS"
CHUNKS_TABLE = "MPR.CLEAN.GUIDANCE_CHUNKS"
CHUNKS_LOAD = "MPR.CLEAN.GUIDANCE_CHUNKS__LOAD"

DOC_COLUMNS = {
    "doc_id": "VARCHAR",
    "title": "VARCHAR",
    "collection": "VARCHAR",
    "url": "VARCHAR",
    "published_on": "DATE",
    "published_source": "VARCHAR",
    "catalog_url": "VARCHAR",
    "storage_uri": "VARCHAR",
    "sha256": "VARCHAR",
    "bytes": "NUMBER",
    "content_type": "VARCHAR",
    "pages": "NUMBER",
    "chunks": "NUMBER",
    "words": "NUMBER",
    "has_text": "BOOLEAN",
    "embedding_model": "VARCHAR",
    "chunker_version": "VARCHAR",
    "downloaded_at": "TIMESTAMP_TZ",
    "processed_at": "TIMESTAMP_TZ",
    "listed_at": "TIMESTAMP_TZ",
}
CHUNK_LOAD_COLUMNS = {
    "chunk_id": "VARCHAR",
    "doc_id": "VARCHAR",
    "ord": "NUMBER",
    "page": "NUMBER",
    "text": "VARCHAR",
    "n_words": "NUMBER",
    "embedding": "ARRAY",
    "embedding_model": "VARCHAR",
}
CHUNKS_DDL = f"""
CREATE TABLE IF NOT EXISTS {CHUNKS_TABLE} (
    CHUNK_ID VARCHAR NOT NULL,
    DOC_ID VARCHAR NOT NULL,
    ORD NUMBER,
    PAGE NUMBER,
    TEXT VARCHAR,
    N_WORDS NUMBER,
    EMBEDDING VECTOR(FLOAT, {DIM}),
    EMBEDDING_MODEL VARCHAR
)"""


def _existing(cur: Any) -> dict[str, tuple[Any, ...]]:
    """doc_id -> (sha256, embedding_model, chunker_version, chunks, pages, words, processed_at)"""
    cur.execute("SHOW TABLES LIKE 'GUIDANCE_DOCS' IN SCHEMA MPR.CLEAN")
    if not cur.fetchall():
        return {}
    cur.execute(
        f"SELECT DOC_ID, SHA256, EMBEDDING_MODEL, CHUNKER_VERSION, CHUNKS, PAGES, WORDS, "
        f"PROCESSED_AT FROM {DOCS_TABLE}"
    )
    return {r[0]: r[1:] for r in cur.fetchall()}


@dg.multi_asset(
    specs=[
        dg.AssetSpec(
            "guidance_docs_table",
            group_name="guidance",
            kinds={"s3", "snowflake"},
            description="MPR.CLEAN.GUIDANCE_DOCS: OIG guidance documents listed today, archived "
            "in raw/guidance_docs/.",
        ),
        dg.AssetSpec(
            "guidance_chunks_table",
            group_name="guidance",
            kinds={"snowflake"},
            description="MPR.CLEAN.GUIDANCE_CHUNKS: passages with VECTOR embeddings (source of "
            "record for the pgvector index).",
        ),
    ],
)
def guidance_docs(
    context: dg.AssetExecutionContext, storage: StorageResource, snowflake: SnowflakeResource
) -> Iterator[dg.MaterializeResult]:
    settings = get_settings()
    store = storage.get()
    model = settings.embedding_model
    now = datetime.now(UTC).isoformat(timespec="seconds")
    with make_client(settings) as client:
        refs = ingest.discover(client)
        context.log.info(f"OIG catalogs list {len(refs)} guidance documents")
        archived: list[ingest.ArchivedDoc] = []
        failed: list[str] = []
        new = 0
        for ref in refs:
            try:
                doc, downloaded = ingest.archive(client, store, ref)
            except Exception as e:  # one broken link must not stop the rest
                context.log.warning(f"could not archive {ref.url}: {type(e).__name__}: {e}")
                failed.append(ref.doc_id)
                continue
            archived.append(doc)
            new += int(downloaded)
    if len(failed) > max(5, len(refs) // 5):
        raise RuntimeError(f"{len(failed)} of {len(refs)} guidance documents failed to download")

    with snowflake.get_connection() as conn:
        cur = conn.cursor()
        cur.execute(
            f"ALTER SESSION SET QUERY_TAG = {sql_literal(f'mpr:{context.run_id}:guidance')}"
        )
        cur.execute(CHUNKS_DDL)
        existing = _existing(cur)
        todo = [
            d
            for d in archived
            if existing.get(d.doc_id, ())[:3] != (d.sha256, model, ingest.CHUNKER_VERSION)
        ]
        context.log.info(f"{new} new downloads; {len(todo)} documents to (re)build passages for")
        processed = [ingest.process(store, d) for d in todo]
        with_text = [p for p in processed if p.chunks]
        if with_text:
            ingest.embed(get_embedder(model), with_text)
        rows = [
            {
                "chunk_id": ingest.chunk_id(p.doc.doc_id, c.ord),
                "doc_id": p.doc.doc_id,
                "ord": c.ord,
                "page": c.page,
                "text": c.text,
                "n_words": c.words,
                "embedding": to_pgvector(v),
                "embedding_model": model,
            }
            for p in with_text
            for c, v in zip(p.chunks, p.vectors if p.vectors is not None else [], strict=True)
        ]
        if todo:
            ids = ", ".join(sql_literal(d.doc_id) for d in todo)
            write_rows(cur, CHUNKS_LOAD, CHUNK_LOAD_COLUMNS, rows, replace=True)
            cur.execute("BEGIN")
            cur.execute(f"DELETE FROM {CHUNKS_TABLE} WHERE DOC_ID IN ({ids})")
            cur.execute(
                f"INSERT INTO {CHUNKS_TABLE} SELECT CHUNK_ID, DOC_ID, ORD, PAGE, TEXT, N_WORDS, "
                f"EMBEDDING::VECTOR(FLOAT, {DIM}), EMBEDDING_MODEL FROM {CHUNKS_LOAD}"
            )
            cur.execute("COMMIT")
            cur.execute(f"DROP TABLE IF EXISTS {CHUNKS_LOAD}")

        stats = {p.doc.doc_id: p for p in processed}
        doc_rows = []
        for d in archived:
            p = stats.get(d.doc_id)
            prev = existing.get(d.doc_id)
            chunks = len(p.chunks) if p else int(prev[3]) if prev else 0
            doc_rows.append(
                {
                    "doc_id": d.doc_id,
                    "title": d.title,
                    "collection": d.collection,
                    "url": d.url,
                    "published_on": d.published,
                    "published_source": d.published_source if d.published else None,
                    "catalog_url": d.catalog_url,
                    "storage_uri": store.uri(d.key),
                    "sha256": d.sha256,
                    "bytes": d.bytes,
                    "content_type": d.content_type,
                    "pages": p.pages if p else (int(prev[4]) if prev else 0),
                    "chunks": chunks,
                    "words": p.words if p else (int(prev[5]) if prev else 0),
                    "has_text": chunks > 0,
                    "embedding_model": model,
                    "chunker_version": ingest.CHUNKER_VERSION,
                    "downloaded_at": d.downloaded_at,
                    "processed_at": now if p else (str(prev[6]) if prev else now),
                    "listed_at": now,
                }
            )
        replace_table(cur, DOCS_TABLE, DOC_COLUMNS, doc_rows)
        # documents OIG no longer lists: their passages go too (withdrawn guidance isn't cited)
        cur.execute(
            f"DELETE FROM {CHUNKS_TABLE} WHERE DOC_ID NOT IN (SELECT DOC_ID FROM {DOCS_TABLE})"
        )
        cur.execute(f"SELECT COUNT(*), COUNT(DISTINCT DOC_ID) FROM {CHUNKS_TABLE}")
        n_chunks, n_docs_with_chunks = cur.fetchone() or (0, 0)

    no_text = [r["doc_id"] for r in doc_rows if not r["has_text"]]
    yield dg.MaterializeResult(
        asset_key="guidance_docs_table",
        metadata={
            "documents": len(doc_rows),
            "new_downloads": new,
            "failed_downloads": dg.MetadataValue.json(failed),
            "no_text_layer": dg.MetadataValue.json(no_text),
            "by_collection": dg.MetadataValue.md(
                markdown_table(
                    [
                        {"collection": c, "documents": sum(r["collection"] == c for r in doc_rows)}
                        for c in sorted({str(r["collection"]) for r in doc_rows})
                    ]
                )
            ),
        },
    )
    yield dg.MaterializeResult(
        asset_key="guidance_chunks_table",
        metadata={
            "passages": int(n_chunks),
            "documents_with_passages": int(n_docs_with_chunks),
            "rebuilt_documents": len(todo),
            "embedding_model": model,
        },
    )
