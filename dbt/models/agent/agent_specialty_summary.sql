-- Ask the data: Medicare Part B totals per specialty and data year (all providers).
select
    data_year,
    specialty,
    specialty_group,
    count(*)                                                as providers,
    sum(benes)                                              as beneficiaries,
    sum(services)                                           as services,
    sum(payment_amount)                                     as medicare_payment_usd,
    avg(payment_amount)                                     as avg_payment_per_provider_usd
from {{ ref('provider_year_features') }}
where specialty is not null
group by data_year, specialty, specialty_group
