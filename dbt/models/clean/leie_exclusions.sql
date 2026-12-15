-- One row per LEIE exclusion action ever seen, current or not.
--
-- LEIE's full file lists only current exclusions: reinstated people disappear. History is rebuilt
-- from every archived monthly snapshot plus the monthly supplements (new exclusions and
-- reinstatements). Attributes come from the most recent record of each exclusion; the NPI is the
-- most recent non-null one.

with records as (
    select exclusion_id, last_name, first_name, middle_name, business_name, is_individual,
           general_category, specialty, upin, npi, birth_date, address, city, state, zip,
           excl_type, excl_date, waiver_date, waiver_state,
           release, 'snapshot' as record_source, 1 as source_priority
    from {{ ref('stg_leie__snapshots') }}

    union all

    select exclusion_id, last_name, first_name, middle_name, business_name, is_individual,
           general_category, specialty, upin, npi, birth_date, address, city, state, zip,
           excl_type, excl_date, waiver_date, waiver_state,
           release, 'supplement_' || kind as record_source,
           case kind when 'excl' then 2 else 3 end as source_priority
    from {{ ref('stg_leie__supplements') }}
),

latest_snapshot as (
    select max(release) as release from {{ ref('stg_leie__snapshots') }}
),

latest_record as (
    select *
    from records
    qualify row_number() over (
        partition by exclusion_id order by release desc, source_priority, address
    ) = 1
),

latest_npi as (
    select exclusion_id, npi
    from records
    where npi is not null
    qualify row_number() over (
        partition by exclusion_id order by release desc, source_priority, npi
    ) = 1
),

history as (
    select
        r.exclusion_id,
        min(r.release)                                                   as first_seen_release,
        max(r.release)                                                   as last_seen_release,
        max(case when r.record_source = 'snapshot' and r.release = ls.release
                 then 1 else 0 end) = 1                                  as in_latest_snapshot,
        count(distinct case when r.record_source = 'snapshot' then r.release end)
                                                                         as snapshots_seen
    from records r
    cross join latest_snapshot ls
    group by r.exclusion_id
),

reinstatements as (
    select exclusion_id, max(reinstatement_date) as reinstatement_date
    from {{ ref('leie_reinstatements') }}
    group by exclusion_id
)

select
    l.exclusion_id,
    l.is_individual,
    l.last_name,
    l.first_name,
    l.middle_name,
    l.business_name,
    l.birth_date,
    l.general_category,
    l.specialty,
    l.upin,
    n.npi,
    l.address,
    l.city,
    l.state,
    l.zip,
    l.excl_type,
    t.authority                                         as excl_authority,
    coalesce(t.fraud_related, false)                    as fraud_related,
    l.excl_date,
    extract(year from l.excl_date)                      as excl_year,
    l.waiver_date,
    l.waiver_state,
    r.reinstatement_date,
    case
        when h.in_latest_snapshot then 'current'
        when r.reinstatement_date is not null then 'reinstated'
        else 'no_longer_listed'
    end                                                 as listing_status,
    h.in_latest_snapshot,
    h.snapshots_seen,
    h.first_seen_release,
    h.last_seen_release,
    l.record_source                                     as latest_record_source
from latest_record l
join history h on h.exclusion_id = l.exclusion_id
left join latest_npi n on n.exclusion_id = l.exclusion_id
left join reinstatements r on r.exclusion_id = l.exclusion_id
left join {{ ref('exclusion_types') }} t on t.excl_type = l.excl_type
