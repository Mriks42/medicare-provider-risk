-- Data health: the last 100 pipeline runs with status, duration and Snowflake credits.
-- credits_estimated comes from the run's own query history at the end of the run;
-- credits_metered from Snowflake's hourly metering, filled in by a later run: each hour is split
-- across the runs active in it by their time in that hour (it can include other use of the
-- warehouse in those hours).

{{ config(materialized='view') }}

select
    run_key,
    job,
    env,
    status,
    started_at,
    finished_at,
    cast(seconds as double)             as seconds,
    image_tag,
    git_sha,
    cast(credits_estimated as double)   as credits_estimated,
    cast(credits_metered as double)     as credits_metered,
    failed_steps,
    error,
    note
from {{ source('ops', 'pipeline_runs') }}
qualify row_number() over (order by started_at desc) <= 100
