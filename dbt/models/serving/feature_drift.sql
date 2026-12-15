-- Feature drift of the latest scoring run: PSI of each feature between the latest scored data
-- year and the one before (< 0.1 stable, 0.1-0.25 moderate, >= 0.25 major). "model_score" is
-- the drift of the score distribution itself.

{{ config(materialized='view') }}

with latest as (
    select score_run_id
    from {{ source('ops', 'feature_drift') }}
    qualify row_number() over (order by computed_at desc) = 1
)

select
    f.score_run_id,
    cast(f.ref_year as integer)             as ref_year,
    cast(f.cur_year as integer)             as cur_year,
    f.feature,
    f.label,
    cast(f.psi as double)                   as psi,
    f.level,
    cast(f.ref_mean as double)              as ref_mean,
    cast(f.cur_mean as double)              as cur_mean,
    cast(f.ref_median as double)            as ref_median,
    cast(f.cur_median as double)            as cur_median,
    cast(f.ref_missing_share as double)     as ref_missing_share,
    cast(f.cur_missing_share as double)     as cur_missing_share,
    f.computed_at
from {{ source('ops', 'feature_drift') }} f
join latest l on l.score_run_id = f.score_run_id
