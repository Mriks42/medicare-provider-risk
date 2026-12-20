-- Guidance passages with their embeddings, exported to Postgres (pgvector) for the worker's
-- searches. The vector travels as JSON text; postgres_load declares the column vector(384).
select
    chunk_id,
    doc_id,
    cast(ord as integer)                    as ord,
    cast(page as integer)                   as page,
    text,
    cast(n_words as integer)                as n_words,
    {{ vector_to_json('embedding') }}       as embedding,
    embedding_model
from {{ source('guidance', 'guidance_chunks') }}
