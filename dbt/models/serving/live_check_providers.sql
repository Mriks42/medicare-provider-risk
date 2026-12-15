-- Live check detail: one row per newly excluded provider per monthly LEIE file and check kind.

{{ config(materialized='view') }}

select
    check_kind,
    leie_month,
    published_on,
    first_downloaded_at,
    exclusion_id,
    npi,
    excl_date,
    excl_type,
    cast(fraud_related as boolean)          as fraud_related,
    score_run_id,
    model_version,
    scores_finished_at,
    cast(data_year as integer)      as data_year,
    cast(in_scored_population as boolean)   as in_scored_population,
    cast(score as double)           as score,
    cast(rank as integer)           as rank,
    cast(n_scored as integer)       as n_scored,
    cast(percentile as double)      as percentile,
    tier,
    checked_at
from {{ source('ops', 'live_check_providers') }}
