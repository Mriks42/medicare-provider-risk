-- Billing history for every provider in the latest scoring run, all data years, with the main
-- peer comparisons (z-score within specialty x state, percentile within specialty nationally).
-- Feeds the profile charts ("billing over the years, vs peers").

with latest_run as (
    select score_run_id
    from {{ source('ml', 'score_runs') }}
    where status = 'complete'
    qualify row_number() over (order by finished_at desc) = 1
),

scored_npis as (
    select distinct s.npi
    from {{ source('ml', 'scores') }} s
    join latest_run r on r.score_run_id = s.score_run_id
)

select
    f.npi,
    f.data_year,
    f.specialty,
    f.state,
    f.benes,
    f.services,
    f.hcpcs_codes,
    f.submitted_charges,
    f.allowed_amount,
    f.payment_amount,
    f.pay_per_bene,
    f.services_per_bene,
    f.pay_per_service,
    f.payment_yoy,
    f.drug_pay_share,
    f.pay_per_bene_z_spec_state,
    f.pay_per_bene_pctl_spec,
    f.services_per_bene_z_spec_state,
    f.services_per_bene_pctl_spec,
    f.pay_per_service_z_spec_state,
    f.pay_per_service_pctl_spec,
    f.payment_amount_z_spec_state,
    f.payment_amount_pctl_spec,
    f.n_peers_spec_state
from {{ ref('provider_year_features') }} f
join scored_npis n on n.npi = f.npi
