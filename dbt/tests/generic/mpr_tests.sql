{#
  Project generic tests (no package dependency, so CI needs no `dbt deps` network access).
  A test fails when its query returns rows.
#}

{# The combination of columns is unique, e.g. (npi, data_year). #}
{% test unique_combination_of_columns(model, combination_of_columns) %}
select {{ combination_of_columns | join(', ') }}, count(*) as n
from {{ model }}
group by {{ combination_of_columns | join(', ') }}
having count(*) > 1
{% endtest %}


{# Every non-null value matches a regular expression (whole string). #}
{% test matches_pattern(model, column_name, pattern) %}
select {{ column_name }}
from {{ model }}
where {{ column_name }} is not null
  and not {{ mpr.regex_full_match(column_name, pattern) }}
{% endtest %}


{# Rows per group (e.g. per data year) stay inside an expected range. #}
{% test row_count_per_group_between(model, group_by, min_rows, max_rows) %}
select {{ group_by }}, count(*) as n
from {{ model }}
group by {{ group_by }}
having count(*) < {{ min_rows }} or count(*) > {{ max_rows }}
{% endtest %}


{# Number of rows in the whole model stays inside an expected range. #}
{% test row_count_between(model, min_rows, max_rows) %}
select n from (select count(*) as n from {{ model }}) t
where n < {{ min_rows }} or n > {{ max_rows }}
{% endtest %}


{# Same number of rows as another model (e.g. one feature row per provider-year). #}
{% test equal_row_count(model, compare_model) %}
select a.n as model_rows, b.n as compare_rows
from (select count(*) as n from {{ model }}) a
cross join (select count(*) as n from {{ compare_model }}) b
where a.n <> b.n
{% endtest %}


{# A boolean expression holds for every row. #}
{% test expression_is_true(model, expression) %}
select * from {{ model }} where not ({{ expression }})
{% endtest %}
