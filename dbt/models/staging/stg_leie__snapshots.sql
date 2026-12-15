-- OIG LEIE full monthly database, one row per record per monthly release.
-- Nothing is collapsed here: every release is kept so history can be rebuilt (see leie_exclusions).

select
    {{ leie_clean_columns() }},
    _release                as release,
    _label                  as release_label,
    cast(_covers_through as date) as covers_through,
    _source_url             as source_url
from {{ source('raw', 'leie_snapshots') }}
