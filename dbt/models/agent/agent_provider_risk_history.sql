-- Ask the data: risk scores per provider and data year from the latest complete scoring run of
-- each model version (risk history across years).
select
    npi,
    data_year,
    model_version,
    rank                                                    as risk_rank,
    percentile                                              as risk_percentile,
    tier                                                    as risk_tier,
    n_scored                                                as providers_scored,
    scored_at
from {{ ref('provider_scores') }}
