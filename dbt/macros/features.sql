{#
  Feature SQL for one row per provider-year, as a macro so the leakage test can rebuild it from
  provider_year rows with data_year <= cutoff_year and compare (tests/assert_features_use_only_past.sql).

  Everything for year t comes from year t (the provider's own totals and same-year peers) or
  year t-1 (year-over-year change). Nothing reads a later year.

  Peer comparisons use ln(x + 1), because payments and volumes are heavily skewed (median payment
  per beneficiary $179, 99th percentile $2,711 in 2021-2023). z-scores need at least
  var('peer_min_n') providers in the group; otherwise they are NULL.
#}

{% macro ratio(numerator, denominator) -%}
    cast({{ numerator }} as double) / nullif(cast({{ denominator }} as double), 0)
{%- endmacro %}

{% macro peer_measures() -%}
    {{ return([
        'pay_per_bene', 'std_pay_per_bene', 'services_per_bene', 'pay_per_service',
        'services_per_code', 'charge_to_allowed', 'payment_amount', 'benes', 'bene_avg_risk_score'
    ]) }}
{%- endmacro %}

{% macro chronic_condition_columns() -%}
    {{ return([
        'bene_cc_bh_adhd_othcd_pct', 'bene_cc_bh_alcohol_drug_pct', 'bene_cc_bh_tobacco_pct',
        'bene_cc_bh_alz_nonalzdem_pct', 'bene_cc_bh_anxiety_pct', 'bene_cc_bh_bipolar_pct',
        'bene_cc_bh_mood_pct', 'bene_cc_bh_depress_pct', 'bene_cc_bh_pd_pct', 'bene_cc_bh_ptsd_pct',
        'bene_cc_bh_schizo_othpsy_pct', 'bene_cc_ph_asthma_pct', 'bene_cc_ph_afib_pct',
        'bene_cc_ph_cancer6_pct', 'bene_cc_ph_ckd_pct', 'bene_cc_ph_copd_pct',
        'bene_cc_ph_diabetes_pct', 'bene_cc_ph_hf_nonihd_pct', 'bene_cc_ph_hyperlipidemia_pct',
        'bene_cc_ph_hypertension_pct', 'bene_cc_ph_ischemicheart_pct', 'bene_cc_ph_osteoporosis_pct',
        'bene_cc_ph_parkinson_pct', 'bene_cc_ph_arthritis_pct', 'bene_cc_ph_stroke_tia_pct'
    ]) }}
{%- endmacro %}

{% macro provider_year_features_sql(cutoff_year=none) -%}
{%- set peer_min = var('peer_min_n') -%}
with base as (
    select * from {{ ref('provider_year') }}
    {%- if cutoff_year is not none %}
    where data_year <= {{ cutoff_year }}
    {%- endif %}
),

measures as (
    select
        npi,
        data_year,
        is_individual,
        specialty,
        specialty_group,
        state,
        state_kind,
        ruca_class,
        medicare_participating,

        -- volume and payments
        total_beneficiaries                                         as benes,
        total_services                                              as services,
        total_hcpcs_codes                                           as hcpcs_codes,
        total_submitted_charges                                     as submitted_charges,
        total_allowed_amount                                        as allowed_amount,
        total_payment_amount                                        as payment_amount,
        total_standardized_amount                                   as standardized_amount,

        -- intensity
        {{ ratio('total_services', 'total_beneficiaries') }}        as services_per_bene,
        {{ ratio('total_payment_amount', 'total_beneficiaries') }}  as pay_per_bene,
        {{ ratio('total_standardized_amount', 'total_beneficiaries') }} as std_pay_per_bene,
        {{ ratio('total_payment_amount', 'total_services') }}       as pay_per_service,
        {{ ratio('total_services', 'total_hcpcs_codes') }}          as services_per_code,
        {{ ratio('total_submitted_charges', 'total_allowed_amount') }} as charge_to_allowed,

        -- mix ('*' suppressed drug or medical totals are NULL, so the shares are NULL too)
        {{ ratio('drug_services', 'total_services') }}              as drug_service_share,
        {{ ratio('drug_payment_amount', 'total_payment_amount') }}  as drug_pay_share,
        bene_avg_age,
        bene_avg_risk_score,
        {{ ratio('bene_dual', 'bene_dual + bene_nondual') }}        as dual_share,
        {{ ratio('bene_female', 'bene_female + bene_male') }}       as female_share,
        {{ ratio('bene_age_lt_65', 'total_beneficiaries') }}        as under_65_share,
        {{ ratio('bene_age_gt_84', 'total_beneficiaries') }}        as over_84_share,
        {%- for c in chronic_condition_columns() %}
        {{ c }},
        {%- endfor %}

        -- history up to and including year t
        count(*) over (
            partition by npi order by data_year rows between unbounded preceding and current row
        )                                                           as years_billed_to_date
    from base
),

prior_year as (
    select
        npi,
        data_year + 1       as data_year,
        benes               as prev_benes,
        services            as prev_services,
        payment_amount      as prev_payment_amount,
        pay_per_bene        as prev_pay_per_bene,
        services_per_bene   as prev_services_per_bene
    from measures
),

with_change as (
    select
        m.*,
        p.npi is not null                                                       as has_prior_year,
        {{ ratio('m.benes - p.prev_benes', 'p.prev_benes') }}                   as benes_yoy,
        {{ ratio('m.services - p.prev_services', 'p.prev_services') }}          as services_yoy,
        {{ ratio('m.payment_amount - p.prev_payment_amount', 'p.prev_payment_amount') }}
                                                                                as payment_yoy,
        {{ ratio('m.pay_per_bene - p.prev_pay_per_bene', 'p.prev_pay_per_bene') }}
                                                                                as pay_per_bene_yoy,
        {{ ratio('m.services_per_bene - p.prev_services_per_bene', 'p.prev_services_per_bene') }}
                                                                                as services_per_bene_yoy
    from measures m
    left join prior_year p on p.npi = m.npi and p.data_year = m.data_year
),

logged as (
    select
        w.*,
        {%- for m in peer_measures() %}
        ln(greatest({{ m }}, 0) + 1) as ln_{{ m }}{{ ',' if not loop.last }}
        {%- endfor %}
    from with_change w
)

select
    l.npi,
    l.data_year,
    l.is_individual,
    l.specialty,
    l.specialty_group,
    l.state,
    l.state_kind,
    l.ruca_class,
    l.medicare_participating,
    l.benes,
    l.services,
    l.hcpcs_codes,
    l.submitted_charges,
    l.allowed_amount,
    l.payment_amount,
    l.standardized_amount,
    l.services_per_bene,
    l.pay_per_bene,
    l.std_pay_per_bene,
    l.pay_per_service,
    l.services_per_code,
    l.charge_to_allowed,
    l.drug_service_share,
    l.drug_pay_share,
    l.bene_avg_age,
    l.bene_avg_risk_score,
    l.dual_share,
    l.female_share,
    l.under_65_share,
    l.over_84_share,
    {%- for c in chronic_condition_columns() %}
    l.{{ c }},
    {%- endfor %}
    l.years_billed_to_date,
    l.has_prior_year,
    l.benes_yoy,
    l.services_yoy,
    l.payment_yoy,
    l.pay_per_bene_yoy,
    l.services_per_bene_yoy,
    count(*) over (partition by l.data_year, l.specialty, l.state) as n_peers_spec_state,
    count(*) over (partition by l.data_year, l.specialty)          as n_peers_spec,
    {%- for m in peer_measures() %}
    case when count(l.ln_{{ m }}) over (partition by l.data_year, l.specialty, l.state) >= {{ peer_min }}
         then (l.ln_{{ m }} - avg(l.ln_{{ m }}) over (partition by l.data_year, l.specialty, l.state))
              / nullif(stddev_samp(l.ln_{{ m }}) over (partition by l.data_year, l.specialty, l.state), 0)
    end as {{ m }}_z_spec_state,
    case when count(l.ln_{{ m }}) over (partition by l.data_year, l.specialty) >= {{ peer_min }}
         then (l.ln_{{ m }} - avg(l.ln_{{ m }}) over (partition by l.data_year, l.specialty))
              / nullif(stddev_samp(l.ln_{{ m }}) over (partition by l.data_year, l.specialty), 0)
    end as {{ m }}_z_spec,
    case when l.{{ m }} is not null
         then percent_rank() over (
             partition by l.data_year, l.specialty, l.{{ m }} is null order by l.{{ m }}
         )
    end as {{ m }}_pctl_spec{{ ',' if not loop.last }}
    {%- endfor %}
from logged l
{%- endmacro %}
