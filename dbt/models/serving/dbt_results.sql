-- Data health: every dbt result (models, seeds, tests) of the latest run that ran dbt.

{{ config(materialized='view') }}

with latest as (
    select run_key
    from {{ source('ops', 'dbt_results') }}
    qualify row_number() over (order by completed_at desc) = 1
)

select
    d.run_key,
    d.invocation_id,
    d.unique_id,
    d.resource_type,
    d.name,
    d.status,
    cast(d.failures as integer)             as failures,
    cast(d.rows_affected as integer)        as rows_affected,
    cast(d.execution_seconds as double)     as execution_seconds,
    d.message,
    d.completed_at
from {{ source('ops', 'dbt_results') }} d
join latest l on l.run_key = d.run_key
