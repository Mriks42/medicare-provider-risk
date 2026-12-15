-- The investigator risk list: one row per provider in the latest data year of the latest complete
-- scoring run. A prioritization for investigators, not a fraud verdict.
--
-- rank 1 = highest risk in that year; percentile 100 = top; tier by rank (high = top 1%,
-- elevated = top 5%). prior_year_* is the same provider in the previous scored year of the same
-- run (the model never trained on either year). currently_excluded marks providers LEIE already
-- lists under their own NPI, so investigators can skip them.

with latest_run as (
    select score_run_id
    from {{ source('ml', 'score_runs') }}
    where status = 'complete'
    qualify row_number() over (order by finished_at desc) = 1
),

scores as (
    select
        s.score_run_id,
        s.npi,
        cast(s.data_year as integer)    as data_year,
        cast(s.score as double)         as score,
        cast(s.rank as integer)         as rank,
        cast(s.n_scored as integer)     as n_scored,
        cast(s.percentile as double)    as percentile,
        s.tier,
        s.top_reason,
        s.reasons,
        s.model_version,
        s.scored_at
    from {{ source('ml', 'scores') }} s
    join latest_run r on r.score_run_id = s.score_run_id
),

latest_year as (
    select max(data_year) as data_year from scores
),

exclusions as (
    select npi, excl_date, excl_type, fraud_related
    from {{ ref('leie_exclusions') }}
    where npi is not null and listing_status = 'current'
    qualify row_number() over (partition by npi order by excl_date desc, exclusion_id) = 1
)

select
    s.npi,
    s.data_year,
    case
        when p.is_individual then trim(
            coalesce(p.first_name || ' ', '')
            || coalesce(p.middle_initial || ' ', '')
            || coalesce(p.last_or_org_name, '')
        )
        else p.last_or_org_name
    end                                         as display_name,
    p.last_or_org_name,
    p.first_name,
    p.credentials,
    p.is_individual,
    p.entity_code,
    p.provider_type,
    p.specialty,
    p.specialty_group,
    p.city,
    p.state,
    p.zip5,
    p.ruca_class,
    s.score,
    s.rank,
    s.n_scored,
    s.percentile,
    s.tier,
    s.top_reason,
    s.reasons,
    prior.percentile                            as prior_year_percentile,
    prior.tier                                  as prior_year_tier,
    p.total_beneficiaries,
    p.total_services,
    p.total_payment_amount,
    e.npi is not null                           as currently_excluded,
    e.excl_date                                 as excluded_on,
    e.excl_type                                 as exclusion_type,
    e.fraud_related                             as exclusion_fraud_related,
    s.model_version,
    s.score_run_id,
    s.scored_at
from scores s
join latest_year ly on s.data_year = ly.data_year
join {{ ref('provider_year') }} p on p.npi = s.npi and p.data_year = s.data_year
left join scores prior on prior.npi = s.npi and prior.data_year = s.data_year - 1
left join exclusions e on e.npi = s.npi
