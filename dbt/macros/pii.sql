{#
  Personal data handling.

  pseudonymise: a salted SHA-256 of an identifier. The same input always gives the same
  key, so joins still work, but the key cannot be reversed without the salt. The salt comes
  from the PII_HASH_SALT environment variable; the default is for local development only.

  mask_pii: what a viewer sees depends on their role. On DuckDB the role is a dbt variable;
  on Snowflake the same rule is a masking policy managed by Terraform (Phase 11).
#}

{% macro pseudonymise(expr) -%}
    sha256({{ "'" ~ var('pii_hash_salt') ~ "'" }} || '|' || cast({{ expr }} as varchar))
{%- endmacro %}

{% macro email_key(expr) -%}
    {{ pseudonymise("lower(trim(" ~ expr ~ "))") }}
{%- endmacro %}

{% macro mask_pii(expr, kind='text') -%}
    {%- set role = var('viewer_role') -%}
    {%- if role in ('compliance', 'data_protection') -%}
        {{ expr }}
    {%- elif kind == 'email' -%}
        regexp_replace({{ expr }}, '^[^@]+', '****')
    {%- elif kind == 'phone' -%}
        '*** *** ' || right({{ expr }}, 3)
    {%- else -%}
        '****'
    {%- endif -%}
{%- endmacro %}
