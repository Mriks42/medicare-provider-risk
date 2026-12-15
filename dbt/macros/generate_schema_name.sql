{#
  Use the configured schema name as is (CLEAN, FEATURES, ...) instead of dbt's default
  "<target schema>_<custom schema>". The Snowflake schemas are created by infra/snowflake/setup.sql.
#}
{% macro generate_schema_name(custom_schema_name, node) -%}
    {%- if custom_schema_name is none -%}
        {{ target.schema | trim | upper }}
    {%- else -%}
        {{ custom_schema_name | trim | upper }}
    {%- endif -%}
{%- endmacro %}
