-- Reinstatements from the LEIE monthly supplements, one row per reinstated exclusion.
-- These people are no longer in the full LEIE file, so this is the only record that their
-- exclusion happened. Only the supplements OIG still hosts (about 23 months) are available.

select
    exclusion_id,
    is_individual,
    last_name,
    first_name,
    middle_name,
    business_name,
    npi,
    state,
    excl_type,
    excl_date,
    reinstatement_date,
    supplement_month,
    release
from {{ ref('stg_leie__supplements') }}
where kind = 'rein'
qualify row_number() over (
    partition by exclusion_id order by release desc, reinstatement_date desc
) = 1
