-- Labels: one row per provider-year (npi, data_year t), following PLAN.md section 6.
--
--   label = 1   the provider has a fraud-related LEIE exclusion dated in [Jan 1 of t+1, Dec 31 of t+2]
--   label = 0   no such exclusion
--   label NULL  the 2-year window is not fully observable with the current LEIE yet
--
-- Only NPIs that LEIE gives itself count (owner's decision, M2). A provider-year stays in the
-- data for scoring, but in_training_eval is false when:
--   - prior_exclusion:          any LEIE exclusion dated on or before Dec 31 of t (billing at or
--                               after an exclusion is not "before fraud was caught")
--   - uncertain_match:          an NPI Registry match (any confidence) ties this NPI to a
--                               fraud-related exclusion in the window; we can't tell 1 from 0
--   - nonfraud_only_in_window:  the window holds only non-fraud exclusions (e.g. a license
--                               action), so "0" would be misleading
--   - the window is incomplete
--
-- A window is complete when LEIE covers its end plus one month of grace for late posting:
-- covers_through >= Jan 31 of t+3.
--
-- The *_3y columns repeat the same rules with a 3-year window [t+1, t+3]. They are a sensitivity
-- check only (owner's decision at the M3 checkpoint): the model and app use the 2-year label.

with provider_years as (
    select npi, data_year from {{ ref('provider_year') }}
),

coverage as (
    select max(covers_through) as covers_through from {{ ref('stg_leie__snapshots') }}
),

exclusions as (
    select npi, npi_source, excl_date, excl_type, fraud_related, exclusion_id
    from {{ ref('leie_exclusion_npi') }}
    where npi is not null
),

windows as (
    select
        p.npi,
        p.data_year,
        {{ make_date('p.data_year + 1', 1, 1) }}    as window_start,
        {{ make_date('p.data_year + 2', 12, 31) }}  as window_end,
        {{ make_date('p.data_year', 12, 31) }}      as year_end,
        {{ make_date('p.data_year + 3', 1, 31) }} <= c.covers_through as window_complete,
        {{ make_date('p.data_year + 3', 12, 31) }}  as window_end_3y,
        {{ make_date('p.data_year + 4', 1, 31) }} <= c.covers_through as window_complete_3y,
        c.covers_through
    from provider_years p
    cross join coverage c
),

flags as (
    select
        w.npi,
        w.data_year,
        w.window_start,
        w.window_end,
        w.window_complete,
        w.window_end_3y,
        w.window_complete_3y,
        w.covers_through,
        min(case when e.npi_source = 'leie' and e.fraud_related
                  and e.excl_date between w.window_start and w.window_end
                 then e.excl_date end)                                  as first_fraud_excl_date,
        count(distinct case when e.npi_source = 'leie' and e.fraud_related
                  and e.excl_date between w.window_start and w.window_end
                 then e.exclusion_id end)                               as fraud_exclusions_in_window,
        max(case when e.npi_source = 'leie' and e.fraud_related
                  and e.excl_date between w.window_start and w.window_end
                 then e.excl_type end)                                  as fraud_excl_type,
        max(case when e.npi_source = 'leie' and e.excl_date <= w.year_end
                 then 1 else 0 end) = 1                                 as prior_exclusion,
        max(case when e.npi_source = 'registry' and e.fraud_related
                  and e.excl_date between w.window_start and w.window_end
                 then 1 else 0 end) = 1                                 as uncertain_match,
        max(case when e.npi_source = 'leie' and not e.fraud_related
                  and e.excl_date between w.window_start and w.window_end
                 then 1 else 0 end) = 1                                 as nonfraud_in_window,
        min(case when e.npi_source = 'leie' and e.fraud_related
                  and e.excl_date between w.window_start and w.window_end_3y
                 then e.excl_date end)                                  as first_fraud_excl_date_3y,
        max(case when e.npi_source = 'registry' and e.fraud_related
                  and e.excl_date between w.window_start and w.window_end_3y
                 then 1 else 0 end) = 1                                 as uncertain_match_3y,
        max(case when e.npi_source = 'leie' and not e.fraud_related
                  and e.excl_date between w.window_start and w.window_end_3y
                 then 1 else 0 end) = 1                                 as nonfraud_in_window_3y
    from windows w
    left join exclusions e on e.npi = w.npi
    group by w.npi, w.data_year, w.window_start, w.window_end, w.window_complete,
             w.window_end_3y, w.window_complete_3y, w.covers_through
)

select
    npi,
    data_year,
    case
        when not window_complete then null
        when first_fraud_excl_date is not null then 1
        else 0
    end                                                         as label,
    window_start,
    window_end,
    window_complete,
    covers_through                                              as leie_covers_through,
    first_fraud_excl_date,
    fraud_excl_type,
    fraud_exclusions_in_window,
    prior_exclusion,
    -- registry matches and non-fraud exclusions only cast doubt on a 0, never on a confirmed 1
    uncertain_match and first_fraud_excl_date is null           as uncertain_match,
    nonfraud_in_window and first_fraud_excl_date is null        as nonfraud_only_in_window,
    window_complete
        and not prior_exclusion
        and not (uncertain_match and first_fraud_excl_date is null)
        and not (nonfraud_in_window and first_fraud_excl_date is null)
                                                                as in_training_eval,

    -- 3-year sensitivity labels
    case
        when not window_complete_3y then null
        when first_fraud_excl_date_3y is not null then 1
        else 0
    end                                                         as label_3y,
    window_end_3y,
    window_complete_3y,
    first_fraud_excl_date_3y,
    window_complete_3y
        and not prior_exclusion
        and not (uncertain_match_3y and first_fraud_excl_date_3y is null)
        and not (nonfraud_in_window_3y and first_fraud_excl_date_3y is null)
                                                                as in_training_eval_3y
from flags
