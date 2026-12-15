-- One row per LEIE exclusion with the NPI we attribute to it and how sure we are.
--
--   npi_source = 'leie'      LEIE gives the NPI itself (authoritative).
--   npi_source = 'registry'  matched by name + state through the NPI Registry API (npi_matching).
--
-- Only NPIs that LEIE gives itself may create labels (label_eligible). Owner's decision at the M2
-- checkpoint: the impostor test showed that even 'high' registry matches are often a different
-- person with the same name, because most excluded people without an LEIE NPI never had one.
-- Registry matches (any confidence) mark the provider-year as uncertain instead (see labels).

with exclusions as (
    select * from {{ ref('leie_exclusions') }}
),

matches as (
    select
        exclusion_id,
        nullif(trim(matched_npi), '')       as matched_npi,
        lower(trim(confidence))             as confidence,
        strategy,
        cast(candidates_returned as integer) as candidates_returned,
        cast(name_matches as integer)       as name_matches,
        reason,
        matcher_version,
        matched_at
    from {{ source('matching', 'leie_npi_match_results') }}
)

select
    e.exclusion_id,
    e.is_individual,
    e.excl_type,
    e.fraud_related,
    e.excl_date,
    e.excl_year,
    e.state,
    e.listing_status,
    case
        when e.npi is not null then e.npi
        when m.confidence in ('high', 'medium', 'low') then m.matched_npi
    end                                                 as npi,
    case
        when e.npi is not null then 'leie'
        when m.matched_npi is not null and m.confidence in ('high', 'medium', 'low') then 'registry'
    end                                                 as npi_source,
    case
        when e.npi is not null then 'leie'
        when m.exclusion_id is null then 'not_searched'
        else m.confidence
    end                                                 as match_confidence,
    e.npi is not null                                   as label_eligible,
    m.strategy                                          as match_strategy,
    m.candidates_returned,
    m.name_matches,
    m.reason                                            as match_reason,
    m.matcher_version
from exclusions e
left join matches m on m.exclusion_id = e.exclusion_id
