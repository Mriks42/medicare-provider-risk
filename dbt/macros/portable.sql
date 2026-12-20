{#
  Portable SQL helpers. Models use plain ANSI-ish SQL that Snowflake and DuckDB both accept
  (try_cast, qualify, md5, ||). Anything adapter-specific lives here, dispatched per adapter.
#}

{# A YYYYMMDD string to a DATE. '00000000', '0' and '' (LEIE's "no date") become NULL. #}
{% macro parse_yyyymmdd(expr) -%}
    {{ return(adapter.dispatch('parse_yyyymmdd', 'mpr')(expr)) }}
{%- endmacro %}

{% macro snowflake__parse_yyyymmdd(expr) -%}
    try_to_date(nullif(nullif(trim({{ expr }}), ''), '00000000'), 'YYYYMMDD')
{%- endmacro %}

{% macro default__parse_yyyymmdd(expr) -%}
    try_strptime(nullif(nullif(trim({{ expr }}), ''), '00000000'), '%Y%m%d')::date
{%- endmacro %}


{# A DATE from integer year, month and day expressions. #}
{% macro make_date(year, month, day) -%}
    {{ return(adapter.dispatch('make_date', 'mpr')(year, month, day)) }}
{%- endmacro %}

{% macro snowflake__make_date(year, month, day) -%}
    date_from_parts({{ year }}, {{ month }}, {{ day }})
{%- endmacro %}

{% macro default__make_date(year, month, day) -%}
    make_date(cast({{ year }} as integer), cast({{ month }} as integer), cast({{ day }} as integer))
{%- endmacro %}


{# True when the whole string matches the regular expression. #}
{% macro regex_full_match(expr, pattern) -%}
    {{ return(adapter.dispatch('regex_full_match', 'mpr')(expr, pattern)) }}
{%- endmacro %}

{% macro snowflake__regex_full_match(expr, pattern) -%}
    regexp_like({{ expr }}, '{{ pattern }}')
{%- endmacro %}

{% macro default__regex_full_match(expr, pattern) -%}
    regexp_full_match({{ expr }}, '{{ pattern }}')
{%- endmacro %}


{# Replace every match of a regular expression. #}
{% macro regex_replace_all(expr, pattern, replacement) -%}
    {{ return(adapter.dispatch('regex_replace_all', 'mpr')(expr, pattern, replacement)) }}
{%- endmacro %}

{% macro snowflake__regex_replace_all(expr, pattern, replacement) -%}
    regexp_replace({{ expr }}, '{{ pattern }}', '{{ replacement }}')
{%- endmacro %}

{% macro default__regex_replace_all(expr, pattern, replacement) -%}
    regexp_replace({{ expr }}, '{{ pattern }}', '{{ replacement }}', 'g')
{%- endmacro %}


{# Trimmed, upper-case text; empty strings become NULL. #}
{% macro clean_text(expr) -%}
    nullif(upper(trim({{ expr }})), '')
{%- endmacro %}


{#
  Stable hex key from a list of already-cleaned expressions: md5 of the values joined by '|',
  NULL written as ''. The Python side never recomputes it; it reads the key from the table.
#}
{% macro hash_key(exprs) -%}
    md5(
    {%- for e in exprs %}
        coalesce(cast({{ e }} as varchar), ''){% if not loop.last %} || '|' ||{% endif %}
    {%- endfor %}
    )
{%- endmacro %}


{# Continuous percentile (0-1) of an expression within a GROUP BY. #}
{% macro pctl(expr, fraction) -%}
    {{ return(adapter.dispatch('pctl', 'mpr')(expr, fraction)) }}
{%- endmacro %}

{% macro snowflake__pctl(expr, fraction) -%}
    percentile_cont({{ fraction }}) within group (order by {{ expr }})
{%- endmacro %}

{% macro default__pctl(expr, fraction) -%}
    quantile_cont({{ expr }}, {{ fraction }})
{%- endmacro %}


{# A VECTOR column as JSON text '[0.1,0.2,...]' (the export's transport; pgvector reads it as is).
   On the CI target the fixture already holds the JSON text. #}
{% macro vector_to_json(expr) -%}
    {{ return(adapter.dispatch('vector_to_json', 'mpr')(expr)) }}
{%- endmacro %}

{% macro snowflake__vector_to_json(expr) -%}
    to_json({{ expr }}::array)
{%- endmacro %}

{% macro default__vector_to_json(expr) -%}
    cast({{ expr }} as varchar)
{%- endmacro %}
