-- Guidance documents for the briefs' citations (title, link, publication date). Only documents
-- with a text layer have passages; the rest are listed for completeness.
select
    doc_id,
    title,
    collection,
    url,
    cast(published_on as date)              as published_on,
    published_source,
    catalog_url,
    storage_uri,
    sha256,
    cast(pages as integer)                  as pages,
    cast(chunks as integer)                 as chunks,
    cast(words as integer)                  as words,
    cast(has_text as boolean)               as has_text,
    embedding_model,
    chunker_version,
    cast(listed_at as timestamp)            as listed_at
from {{ source('guidance', 'guidance_docs') }}
