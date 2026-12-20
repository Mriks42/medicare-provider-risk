-- Ask the data: every OIG LEIE exclusion seen since archiving started, current and reinstated.
-- Birth dates and street addresses are left out on purpose.
select
    l.exclusion_id,
    case when l.is_individual then 'individual' else 'organization' end as entity_type,
    l.last_name,
    l.first_name,
    l.business_name,
    l.npi,
    l.general_category,
    l.specialty                                             as leie_specialty,
    l.city,
    l.state,
    l.excl_type                                             as exclusion_type,
    l.excl_authority                                        as exclusion_authority,
    t.description                                           as exclusion_description,
    l.fraud_related,
    l.excl_date                                             as excluded_on,
    l.excl_year                                             as exclusion_year,
    l.reinstatement_date                                    as reinstated_on,
    l.listing_status
from {{ ref('leie_exclusions') }} l
left join {{ ref('exclusion_types') }} t on t.excl_type = l.excl_type
