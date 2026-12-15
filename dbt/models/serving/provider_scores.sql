-- Risk history: every provider-year from every complete scoring run (reasons only in provider_risk).
-- The profile page shows a provider's percentile per data year and how it moved between model
-- versions.

with runs as (
    select score_run_id, model_version, finished_at
    from {{ source('ml', 'score_runs') }}
    where status = 'complete'
)

select
    s.score_run_id,
    s.npi,
    cast(s.data_year as integer)    as data_year,
    cast(s.score as double)         as score,
    cast(s.rank as integer)         as rank,
    cast(s.n_scored as integer)     as n_scored,
    cast(s.percentile as double)    as percentile,
    s.tier,
    s.model_version,
    s.scored_at,
    r.finished_at                   as run_finished_at
from {{ source('ml', 'scores') }} s
join runs r on r.score_run_id = s.score_run_id
