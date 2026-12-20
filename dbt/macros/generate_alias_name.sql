{#
  Models in models/agent are named agent_<view> (dbt model names are unique project-wide, and
  serving already has live_check, peer_groups, ...). Their views in MPR.AGENT drop the prefix, so
  "Ask the data" queries AGENT.PROVIDERS, AGENT.LIVE_CHECK, and so on.
#}
{% macro generate_alias_name(custom_alias_name=none, node=none) -%}
    {%- if custom_alias_name -%}
        {{ custom_alias_name | trim }}
    {%- elif node.resource_type == 'model' and node.fqn[1] == 'agent' and node.name.startswith('agent_') -%}
        {{ node.name[6:] }}
    {%- elif node.version -%}
        {{ node.name ~ "_v" ~ (node.version | replace(".", "_")) }}
    {%- else -%}
        {{ node.name }}
    {%- endif -%}
{%- endmacro %}
