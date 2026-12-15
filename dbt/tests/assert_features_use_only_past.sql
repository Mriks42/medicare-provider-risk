-- depends_on: {{ ref('provider_year') }}
-- depends_on: {{ ref('provider_year_features') }}
{#
  No-leakage test: features for year t must not depend on any data after year t.

  For each data year y except the latest, the feature SQL is rebuilt from provider_year rows with
  data_year <= y only, and every column of year y is compared with the stored table. If any
  feature used a later year (a future value, a peer group that includes later years, a "next
  year" change), the two would differ. Returns the differing rows; empty means no leakage.

  Numbers are compared with a relative tolerance of 1e-9 (sums in a different order can differ
  in the last bits); everything else must be identical.
#}
{%- set years = [] -%}
{%- set columns = [] -%}
{%- if execute -%}
    {%- set result = run_query("select distinct data_year from " ~ ref('provider_year') ~ " order by 1") -%}
    {%- set years = result.columns[0].values() | list -%}
    {%- set columns = adapter.get_columns_in_relation(ref('provider_year_features')) -%}
{%- endif -%}
{#- On Snowflake a few representative cutoffs keep the cost down (each rebuild reprocesses all
    earlier years); CI on fixtures checks every year. var('leakage_test_years') is a JSON list. -#}
{%- set requested = var('leakage_test_years', '[]') -%}
{%- if requested is string -%}{%- set requested = fromjson(requested) -%}{%- endif -%}
{%- set cutoffs = [] -%}
{%- for y in years[:-1] if (requested | length == 0) or (y | int) in requested -%}
    {%- do cutoffs.append(y) -%}
{%- endfor -%}

{%- if cutoffs | length == 0 %}
select 1 as nothing_to_check where 1 = 0
{%- else %}
with stored as (
    select * from {{ ref('provider_year_features') }}
)
{%- for y in cutoffs %}
, rebuilt_{{ loop.index }} as (
    select * from (
        {{ provider_year_features_sql(cutoff_year=y) }}
    ) r
    where data_year = {{ y }}
)
{%- endfor %}

{%- for y in cutoffs %}
{%- set i = loop.index %}
select s.npi, s.data_year, 'value differs' as problem
from stored s
join rebuilt_{{ i }} r on r.npi = s.npi and r.data_year = s.data_year
where
    {%- for c in columns if c.name | lower not in ['npi', 'data_year'] %}
    {%- set a = 's.' ~ c.name %}
    {%- set b = 'r.' ~ c.name %}
    {%- if c.is_number() %}
    (({{ a }} is null) <> ({{ b }} is null)
        or abs({{ a }} - {{ b }}) > 1e-9 * greatest(1, abs({{ a }})))
    {%- else %}
    ({{ a }} is distinct from {{ b }})
    {%- endif %}
    {{- ' or' if not loop.last }}
    {%- endfor %}

union all

select s.npi, s.data_year, 'row missing when later years are removed' as problem
from stored s
left join rebuilt_{{ i }} r on r.npi = s.npi and r.data_year = s.data_year
where s.data_year = {{ y }} and r.npi is null
{{ 'union all' if not loop.last }}
{%- endfor %}
{%- endif %}
