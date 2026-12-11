{#
  Use the custom schema name as is (staging, marts, ...) instead of dbt's default of
  prefixing it with the target schema (main_staging). Clearer names in a local DuckDB file.
  CI and prod get their own isolation from separate databases, set up in Phase 10.
#}
{% macro generate_schema_name(custom_schema_name, node) -%}
    {%- if custom_schema_name is none -%}
        {{ target.schema }}
    {%- else -%}
        {{ custom_schema_name | trim }}
    {%- endif -%}
{%- endmacro %}
