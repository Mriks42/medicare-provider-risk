-- Guidance passages must all use one embedding model: the worker embeds each question with the
-- configured model, and vectors from two models are not comparable.
select count(distinct embedding_model) as models
from {{ ref('guidance_chunks') }}
having count(distinct embedding_model) > 1
