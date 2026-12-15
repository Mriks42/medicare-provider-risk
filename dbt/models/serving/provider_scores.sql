-- Risk history: every provider-year of the latest complete scoring run of each model version
-- (reasons only in provider_risk). The profile page shows a provider's percentile per data year
-- and how it moved between model versions. ML.SCORES keeps every run; re-scoring the same model
-- (e.g. after a new CMS year) supersedes that version's earlier run here.

with runs as (
    select score_run_id, model_version, finished_at
    from {{ source('ml', 'score_runs') }}
    where status = 'complete'
    qualify row_number() over (partition by model_version order by finished_at desc) = 1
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
