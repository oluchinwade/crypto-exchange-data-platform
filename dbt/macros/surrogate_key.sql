{# A stable surrogate key from several columns (same idea as dbt_utils.generate_surrogate_key,
   without adding a package dependency). #}
{% macro dbt_utils_surrogate_key(columns) -%}
    md5(concat_ws('|', {% for c in columns %}coalesce(cast({{ c }} as varchar), '_null_'){% if not loop.last %}, {% endif %}{% endfor %}))
{%- endmacro %}
