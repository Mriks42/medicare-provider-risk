-- The model page: each model version used for scoring, its split, and its results report
-- (test-year metrics vs the baseline, fairness, importance) as JSON.

{{ config(materialized='view') }}

select
    model_name,
    model_version,
    alias,
    model_run_id,
    train_years,
    cast(valid_year as integer)     as valid_year,
    cast(test_year as integer)      as test_year,
    cast(label_window as integer)   as label_window,
    cast(n_features as integer)     as n_features,
    'A provider-year is positive if OIG excluded the provider for a fraud-related reason within the '
    || cast(label_window as varchar) || ' calendar years after the billing year, with the NPI listed in LEIE'
                                    as label_definition,
    'Prioritization for investigators, not a fraud verdict.' as disclaimer,
    report,
    recorded_at
from {{ source('ml', 'models') }}
qualify row_number() over (partition by model_name, model_version order by recorded_at desc) = 1
