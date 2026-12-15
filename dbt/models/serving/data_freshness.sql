-- Data health: the latest freshness check of each source (release, coverage, age, status).

{{ config(materialized='view') }}

select
    source,
    description,
    latest_release,
    coverage,
    cast(age_days as integer) as age_days,
    status,
    detail,
    last_downloaded_at,
    last_loaded_at,
    checked_at,
    run_key
from {{ source('ops', 'source_freshness') }}
qualify row_number() over (partition by source order by checked_at desc) = 1
