-- Ask the data: LEIE exclusion type codes, their legal authority, and which count as fraud-related.
select
    excl_type                                               as exclusion_type,
    authority,
    description,
    cast(fraud_related as boolean)                          as fraud_related,
    rationale
from {{ ref('exclusion_types') }}
