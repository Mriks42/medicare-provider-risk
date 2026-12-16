-- Peer explorer: distribution of the main billing measures per specialty and state in the latest
-- scored year, plus one national row per specialty (state = 'ALL'), with the number of providers
-- in each risk tier. Outliers come from provider_risk / provider_years filtered to the group.

with latest_year as (
    select max(data_year) as data_year from {{ ref('provider_risk') }}
),

rows_ as (
    select
        f.data_year,
        f.specialty,
        f.state,
        f.pay_per_bene,
        f.services_per_bene,
        f.pay_per_service,
        f.payment_amount,
        r.tier
    from {{ ref('provider_year_features') }} f
    join latest_year y on f.data_year = y.data_year
    left join {{ ref('provider_risk') }} r on r.npi = f.npi
    where f.specialty is not null
),

{% set measures = ['pay_per_bene', 'services_per_bene', 'pay_per_service', 'payment_amount'] %}

by_state as (
    select
        data_year,
        specialty,
        state,
        cast(count(*) as integer)                        as providers,
        cast(sum(case when tier = 'high' then 1 else 0 end) as integer)      as tier_high,
        cast(sum(case when tier = 'elevated' then 1 else 0 end) as integer)  as tier_elevated,
        {% for m in measures %}
        {{ pctl(m, 0.25) }}  as {{ m }}_p25,
        {{ pctl(m, 0.5) }}   as {{ m }}_p50,
        {{ pctl(m, 0.75) }}  as {{ m }}_p75,
        {{ pctl(m, 0.9) }}   as {{ m }}_p90,
        {{ pctl(m, 0.99) }}  as {{ m }}_p99{{ "," if not loop.last }}
        {% endfor %}
    from rows_
    where state is not null
    group by data_year, specialty, state
),

national as (
    select
        data_year,
        specialty,
        'ALL'                                           as state,
        cast(count(*) as integer)                        as providers,
        cast(sum(case when tier = 'high' then 1 else 0 end) as integer)      as tier_high,
        cast(sum(case when tier = 'elevated' then 1 else 0 end) as integer)  as tier_elevated,
        {% for m in measures %}
        {{ pctl(m, 0.25) }}  as {{ m }}_p25,
        {{ pctl(m, 0.5) }}   as {{ m }}_p50,
        {{ pctl(m, 0.75) }}  as {{ m }}_p75,
        {{ pctl(m, 0.9) }}   as {{ m }}_p90,
        {{ pctl(m, 0.99) }}  as {{ m }}_p99{{ "," if not loop.last }}
        {% endfor %}
    from rows_
    group by data_year, specialty
)

select * from by_state
union all
select * from national
