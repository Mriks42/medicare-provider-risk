-- depends_on: {{ ref('provider_year_features') }}
-- depends_on: {{ ref('feature_catalog') }}
{#
  Every feature column has a row in seeds/feature_catalog.csv (label, format, sentence), and the
  catalog lists no column that doesn't exist. Returns the mismatches.
#}
{%- set columns = [] -%}
{%- if execute -%}
    {%- set columns = adapter.get_columns_in_relation(ref('provider_year_features')) -%}
{%- endif -%}
{%- set names = [] -%}
{%- for c in columns if c.name | lower not in ['npi', 'data_year'] -%}
    {%- do names.append(c.name | lower) -%}
{%- endfor %}

with feature_columns as (
    {%- if names | length == 0 %}
    select cast(null as varchar) as feature where 1 = 0
    {%- else %}
    {%- for n in names %}
    select '{{ n }}' as feature{{ ' union all' if not loop.last }}
    {%- endfor %}
    {%- endif %}
),

catalog as (
    select lower(feature) as feature from {{ ref('feature_catalog') }}
)

select f.feature, 'missing from feature_catalog' as problem
from feature_columns f
left join catalog c on c.feature = f.feature
where c.feature is null

union all

select c.feature, 'in feature_catalog but not a column' as problem
from catalog c
left join feature_columns f on f.feature = c.feature
where f.feature is null
