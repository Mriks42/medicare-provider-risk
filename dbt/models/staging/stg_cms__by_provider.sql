-- CMS "by Provider": typed and renamed, one row per (npi, data_year).
-- When CMS re-releases a year, only the latest release is kept.

with source as (
    select * from {{ source('raw', 'cms_by_provider') }}
),

latest_release as (
    select *
    from source
    qualify row_number() over (
        partition by trim(rndrng_npi), data_year
        order by _release desc, _loaded_at desc
    ) = 1
)

select
    lpad(trim(rndrng_npi), 10, '0')                     as npi,
    cast(data_year as integer)                          as data_year,

    -- who and where
    {{ clean_text('rndrng_prvdr_last_org_name') }}      as last_or_org_name,
    {{ clean_text('rndrng_prvdr_first_name') }}         as first_name,
    {{ clean_text('rndrng_prvdr_mi') }}                 as middle_initial,
    {{ clean_text('rndrng_prvdr_crdntls') }}            as credentials,
    {{ clean_text('rndrng_prvdr_ent_cd') }}             as entity_code,
    {{ clean_text('rndrng_prvdr_st1') }}                as street_1,
    {{ clean_text('rndrng_prvdr_st2') }}                as street_2,
    {{ clean_text('rndrng_prvdr_city') }}               as city,
    {{ clean_text('rndrng_prvdr_state_abrvtn') }}       as state,
    {{ clean_text('rndrng_prvdr_state_fips') }}         as state_fips,
    {{ clean_text('rndrng_prvdr_zip5') }}               as zip5,
    try_cast(rndrng_prvdr_ruca as double)               as ruca_code,
    nullif(trim(rndrng_prvdr_ruca_desc), '')            as ruca_desc,
    {{ clean_text('rndrng_prvdr_cntry') }}              as country,
    nullif(trim(rndrng_prvdr_type), '')                 as provider_type,
    case upper(trim(rndrng_prvdr_mdcr_prtcptg_ind))
        when 'Y' then true when 'N' then false
    end                                                 as medicare_participating,

    -- totals
    try_cast(tot_hcpcs_cds as integer)                  as total_hcpcs_codes,
    try_cast(tot_benes as integer)                      as total_beneficiaries,
    try_cast(tot_srvcs as double)                       as total_services,
    try_cast(tot_sbmtd_chrg as double)                  as total_submitted_charges,
    try_cast(tot_mdcr_alowd_amt as double)              as total_allowed_amount,
    try_cast(tot_mdcr_pymt_amt as double)               as total_payment_amount,
    try_cast(tot_mdcr_stdzd_amt as double)              as total_standardized_amount,

    -- drug services ('*' = suppressed, '#' = counter-suppressed)
    nullif(trim(drug_sprsn_ind), '')                    as drug_suppression_flag,
    try_cast(drug_tot_hcpcs_cds as integer)             as drug_hcpcs_codes,
    try_cast(drug_tot_benes as integer)                 as drug_beneficiaries,
    try_cast(drug_tot_srvcs as double)                  as drug_services,
    try_cast(drug_sbmtd_chrg as double)                 as drug_submitted_charges,
    try_cast(drug_mdcr_alowd_amt as double)             as drug_allowed_amount,
    try_cast(drug_mdcr_pymt_amt as double)              as drug_payment_amount,
    try_cast(drug_mdcr_stdzd_amt as double)             as drug_standardized_amount,

    -- medical (non-drug) services
    nullif(trim(med_sprsn_ind), '')                     as med_suppression_flag,
    try_cast(med_tot_hcpcs_cds as integer)              as med_hcpcs_codes,
    try_cast(med_tot_benes as integer)                  as med_beneficiaries,
    try_cast(med_tot_srvcs as double)                   as med_services,
    try_cast(med_sbmtd_chrg as double)                  as med_submitted_charges,
    try_cast(med_mdcr_alowd_amt as double)              as med_allowed_amount,
    try_cast(med_mdcr_pymt_amt as double)               as med_payment_amount,
    try_cast(med_mdcr_stdzd_amt as double)              as med_standardized_amount,

    -- beneficiary profile (blank when CMS suppresses a small cell)
    try_cast(bene_avg_age as double)                    as bene_avg_age,
    try_cast(bene_age_lt_65_cnt as integer)             as bene_age_lt_65,
    try_cast(bene_age_65_74_cnt as integer)             as bene_age_65_74,
    try_cast(bene_age_75_84_cnt as integer)             as bene_age_75_84,
    try_cast(bene_age_gt_84_cnt as integer)             as bene_age_gt_84,
    try_cast(bene_feml_cnt as integer)                  as bene_female,
    try_cast(bene_male_cnt as integer)                  as bene_male,
    try_cast(bene_race_wht_cnt as integer)              as bene_race_white,
    try_cast(bene_race_black_cnt as integer)            as bene_race_black,
    try_cast(bene_race_api_cnt as integer)              as bene_race_api,
    try_cast(bene_race_hspnc_cnt as integer)            as bene_race_hispanic,
    try_cast(bene_race_natind_cnt as integer)           as bene_race_native,
    try_cast(bene_race_othr_cnt as integer)             as bene_race_other,
    try_cast(bene_dual_cnt as integer)                  as bene_dual,
    try_cast(bene_ndual_cnt as integer)                 as bene_nondual,
    try_cast(bene_avg_risk_scre as double)              as bene_avg_risk_score,

    -- chronic-condition percentages (2017 on; NULL for 2013-2016)
    try_cast(bene_cc_bh_adhd_othcd_v1_pct as double)    as bene_cc_bh_adhd_othcd_pct,
    try_cast(bene_cc_bh_alcohol_drug_v1_pct as double)  as bene_cc_bh_alcohol_drug_pct,
    try_cast(bene_cc_bh_tobacco_v1_pct as double)       as bene_cc_bh_tobacco_pct,
    try_cast(bene_cc_bh_alz_nonalzdem_v2_pct as double) as bene_cc_bh_alz_nonalzdem_pct,
    try_cast(bene_cc_bh_anxiety_v1_pct as double)       as bene_cc_bh_anxiety_pct,
    try_cast(bene_cc_bh_bipolar_v1_pct as double)       as bene_cc_bh_bipolar_pct,
    try_cast(bene_cc_bh_mood_v2_pct as double)          as bene_cc_bh_mood_pct,
    try_cast(bene_cc_bh_depress_v1_pct as double)       as bene_cc_bh_depress_pct,
    try_cast(bene_cc_bh_pd_v1_pct as double)            as bene_cc_bh_pd_pct,
    try_cast(bene_cc_bh_ptsd_v1_pct as double)          as bene_cc_bh_ptsd_pct,
    try_cast(bene_cc_bh_schizo_othpsy_v1_pct as double) as bene_cc_bh_schizo_othpsy_pct,
    try_cast(bene_cc_ph_asthma_v2_pct as double)        as bene_cc_ph_asthma_pct,
    try_cast(bene_cc_ph_afib_v2_pct as double)          as bene_cc_ph_afib_pct,
    try_cast(bene_cc_ph_cancer6_v2_pct as double)       as bene_cc_ph_cancer6_pct,
    try_cast(bene_cc_ph_ckd_v2_pct as double)           as bene_cc_ph_ckd_pct,
    try_cast(bene_cc_ph_copd_v2_pct as double)          as bene_cc_ph_copd_pct,
    try_cast(bene_cc_ph_diabetes_v2_pct as double)      as bene_cc_ph_diabetes_pct,
    try_cast(bene_cc_ph_hf_nonihd_v2_pct as double)     as bene_cc_ph_hf_nonihd_pct,
    try_cast(bene_cc_ph_hyperlipidemia_v2_pct as double) as bene_cc_ph_hyperlipidemia_pct,
    try_cast(bene_cc_ph_hypertension_v2_pct as double)  as bene_cc_ph_hypertension_pct,
    try_cast(bene_cc_ph_ischemicheart_v2_pct as double) as bene_cc_ph_ischemicheart_pct,
    try_cast(bene_cc_ph_osteoporosis_v2_pct as double)  as bene_cc_ph_osteoporosis_pct,
    try_cast(bene_cc_ph_parkinson_v2_pct as double)     as bene_cc_ph_parkinson_pct,
    try_cast(bene_cc_ph_arthritis_v2_pct as double)     as bene_cc_ph_arthritis_pct,
    try_cast(bene_cc_ph_stroke_tia_v2_pct as double)    as bene_cc_ph_stroke_tia_pct,

    -- lineage
    _release                                            as release,
    _source_url                                         as source_url
from latest_release
