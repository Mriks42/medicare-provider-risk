-- Ask the data: distribution of billing measures per specialty and state in the latest scored year
-- (state 'ALL' = the specialty nationally), with how many providers are in each risk tier.
select
    data_year,
    specialty,
    state,
    providers,
    tier_high                                               as high_tier_providers,
    tier_elevated                                           as elevated_tier_providers,
    pay_per_bene_p50                                        as payment_per_beneficiary_median_usd,
    pay_per_bene_p90                                        as payment_per_beneficiary_p90_usd,
    pay_per_bene_p99                                        as payment_per_beneficiary_p99_usd,
    services_per_bene_p50                                   as services_per_beneficiary_median,
    services_per_bene_p90                                   as services_per_beneficiary_p90,
    pay_per_service_p50                                     as payment_per_service_median_usd,
    payment_amount_p50                                      as medicare_payment_median_usd,
    payment_amount_p90                                      as medicare_payment_p90_usd,
    payment_amount_p99                                      as medicare_payment_p99_usd
from {{ ref('peer_groups') }}
