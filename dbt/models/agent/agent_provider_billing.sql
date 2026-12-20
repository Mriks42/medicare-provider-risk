-- Ask the data: Medicare Part B billing per provider and data year, every provider and year
-- loaded (2013 onwards), with the main peer comparisons.
select
    npi,
    data_year,
    case when is_individual then 'individual' else 'organization' end as entity_type,
    specialty,
    specialty_group,
    state,
    ruca_class                                              as urban_rural,
    benes                                                   as beneficiaries,
    services,
    hcpcs_codes                                             as distinct_hcpcs_codes,
    submitted_charges                                       as submitted_charges_usd,
    allowed_amount                                          as allowed_amount_usd,
    payment_amount                                          as medicare_payment_usd,
    pay_per_bene                                            as payment_per_beneficiary_usd,
    services_per_bene                                       as services_per_beneficiary,
    pay_per_service                                         as payment_per_service_usd,
    payment_yoy                                             as payment_change_vs_prior_year,
    drug_pay_share                                          as drug_payment_share,
    pay_per_bene_z_spec_state                               as payment_per_beneficiary_z_in_specialty_state,
    pay_per_bene_pctl_spec * 100                            as payment_per_beneficiary_pctl_in_specialty,
    services_per_bene_pctl_spec * 100                       as services_per_beneficiary_pctl_in_specialty,
    payment_amount_pctl_spec * 100                          as medicare_payment_pctl_in_specialty
from {{ ref('provider_year_features') }}
