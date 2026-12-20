-- Ask the data: the live check per monthly LEIE file - how highly the model had ranked the
-- providers that file newly excluded for fraud (random ranking: 1% in the top 1%).
select
    leie_month,
    check_kind,
    model_version,
    published_on,
    scored_year,
    new_exclusions,
    fraud_related                                           as fraud_related_exclusions,
    fraud_in_scored_year                                    as fraud_excluded_in_scored_year,
    median_percentile,
    in_top_1pct,
    in_top_5pct,
    in_top_10pct
from {{ ref('live_check') }}
