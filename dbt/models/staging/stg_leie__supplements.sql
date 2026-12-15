-- OIG LEIE monthly supplements: new exclusions (kind = 'excl') and reinstatements ('rein').
-- A month's file can be re-posted; only its latest release is kept.

with source as (
    select * from {{ source('raw', 'leie_supplements') }}
    qualify dense_rank() over (partition by _month, _kind order by _release desc) = 1
)

select
    {{ leie_clean_columns() }},
    _month                  as supplement_month,
    lower(trim(_kind))      as kind,
    _release                as release,
    _source_url             as source_url
from source
