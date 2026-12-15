-- The live check per monthly LEIE file: of the providers it newly excluded for fraud (NPI given
-- by LEIE) who appear in the scored billing year before their exclusion, how high did the model
-- rank them? A random list puts 1% of them in the top 1%; lift_top_1pct compares with that.
--
-- prospective:   scores that existed before the pipeline downloaded the file (the real test)
-- retrospective: the current scores, which backfill the months before scoring started

{{ config(materialized='view') }}

with d as (
    select
        check_kind,
        leie_month,
        model_version,
        published_on,
        cast(data_year as integer)      as data_year,
        cast(fraud_related as boolean)          as fraud_related,
        npi,
        cast(in_scored_population as boolean)   as in_scored_population,
        cast(percentile as double)      as percentile,
        cast(rank as integer)           as rank,
        cast(n_scored as integer)       as n_scored,
        tier
    from {{ source('ops', 'live_check_providers') }}
),

agg as (
    select
        check_kind,
        leie_month,
        model_version,
        min(published_on)                                               as published_on,
        max(data_year)                                                  as scored_year,
        count(*)                                                        as new_exclusions,
        sum(case when fraud_related then 1 else 0 end)                  as fraud_related,
        sum(case when fraud_related and npi is not null then 1 else 0 end) as fraud_with_npi,
        sum(case when fraud_related and in_scored_population then 1 else 0 end) as fraud_in_scored_year,
        median(case when fraud_related and in_scored_population then percentile end)
                                                                        as median_percentile,
        sum(case when fraud_related and tier = 'high' then 1 else 0 end)   as in_top_1pct,
        sum(case when fraud_related and rank <= 0.05 * n_scored then 1 else 0 end) as in_top_5pct,
        sum(case when fraud_related and rank <= 0.10 * n_scored then 1 else 0 end) as in_top_10pct
    from d
    group by check_kind, leie_month, model_version
)

select
    *,
    fraud_in_scored_year * 0.01                                         as expected_top_1pct,
    case when fraud_in_scored_year > 0
         then in_top_1pct / (fraud_in_scored_year * 0.01) end           as lift_top_1pct
from agg
