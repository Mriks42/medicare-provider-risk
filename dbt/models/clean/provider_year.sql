-- One row per provider (NPI) per CMS data year: typed billing totals and beneficiary profile,
-- with a standardized specialty and state. The input to features (M3).

with billing as (
    select * from {{ ref('stg_cms__by_provider') }}
),

specialty_map as (
    select * from {{ ref('specialty_map') }}
),

states as (
    select * from {{ ref('state_codes') }}
)

select
    b.npi,
    b.data_year,
    b.entity_code,
    b.entity_code = 'I'                                     as is_individual,
    b.last_or_org_name,
    b.first_name,
    b.middle_initial,
    b.credentials,

    b.provider_type,
    coalesce(m.specialty, b.provider_type)                  as specialty,
    coalesce(m.specialty_group, 'unmapped')                 as specialty_group,

    b.street_1,
    b.street_2,
    b.city,
    b.state,
    coalesce(s.kind, 'unknown')                             as state_kind,
    b.state_fips,
    b.zip5,
    b.country,
    b.ruca_code,
    b.ruca_desc,
    case
        when b.ruca_code is null then null
        when b.ruca_code < 4 then 'urban'
        when b.ruca_code < 7 then 'micropolitan'
        when b.ruca_code < 10 then 'small_town'
        else 'rural'
    end                                                     as ruca_class,
    b.medicare_participating,

    b.total_hcpcs_codes,
    b.total_beneficiaries,
    b.total_services,
    b.total_submitted_charges,
    b.total_allowed_amount,
    b.total_payment_amount,
    b.total_standardized_amount,

    b.drug_suppression_flag,
    b.drug_hcpcs_codes,
    b.drug_beneficiaries,
    b.drug_services,
    b.drug_submitted_charges,
    b.drug_allowed_amount,
    b.drug_payment_amount,
    b.drug_standardized_amount,

    b.med_suppression_flag,
    b.med_hcpcs_codes,
    b.med_beneficiaries,
    b.med_services,
    b.med_submitted_charges,
    b.med_allowed_amount,
    b.med_payment_amount,
    b.med_standardized_amount,

    b.bene_avg_age,
    b.bene_age_lt_65,
    b.bene_age_65_74,
    b.bene_age_75_84,
    b.bene_age_gt_84,
    b.bene_female,
    b.bene_male,
    b.bene_race_white,
    b.bene_race_black,
    b.bene_race_api,
    b.bene_race_hispanic,
    b.bene_race_native,
    b.bene_race_other,
    b.bene_dual,
    b.bene_nondual,
    b.bene_avg_risk_score,

    b.bene_cc_bh_adhd_othcd_pct,
    b.bene_cc_bh_alcohol_drug_pct,
    b.bene_cc_bh_tobacco_pct,
    b.bene_cc_bh_alz_nonalzdem_pct,
    b.bene_cc_bh_anxiety_pct,
    b.bene_cc_bh_bipolar_pct,
    b.bene_cc_bh_mood_pct,
    b.bene_cc_bh_depress_pct,
    b.bene_cc_bh_pd_pct,
    b.bene_cc_bh_ptsd_pct,
    b.bene_cc_bh_schizo_othpsy_pct,
    b.bene_cc_ph_asthma_pct,
    b.bene_cc_ph_afib_pct,
    b.bene_cc_ph_cancer6_pct,
    b.bene_cc_ph_ckd_pct,
    b.bene_cc_ph_copd_pct,
    b.bene_cc_ph_diabetes_pct,
    b.bene_cc_ph_hf_nonihd_pct,
    b.bene_cc_ph_hyperlipidemia_pct,
    b.bene_cc_ph_hypertension_pct,
    b.bene_cc_ph_ischemicheart_pct,
    b.bene_cc_ph_osteoporosis_pct,
    b.bene_cc_ph_parkinson_pct,
    b.bene_cc_ph_arthritis_pct,
    b.bene_cc_ph_stroke_tia_pct,

    b.release,
    b.source_url
from billing b
left join specialty_map m on m.provider_type = b.provider_type
left join states s on s.code = b.state
