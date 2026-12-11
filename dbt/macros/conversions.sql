{#
  Type and timezone conversions used by staging. Every timestamp in the warehouse is UTC,
  stored without a zone. The session time zone is UTC (see profiles.yml).

  Each source writes time differently, so each format gets its own macro:
    utc_ts                 ISO 8601 or Postgres text with an offset or Z
    london_naive_to_utc    local London time with no offset (the KYC vendor)
    epoch_s_to_utc         epoch seconds (market data API)
    epoch_ms_to_utc        epoch milliseconds (CDC commit timestamps)
#}

{% macro utc_ts(expr) -%}
    cast(cast(nullif({{ expr }}, '') as timestamptz) as timestamp)
{%- endmacro %}

{% macro london_naive_to_utc(expr) -%}
    {#- Ambiguous times in the October clock change resolve to the first occurrence. -#}
    cast(timezone('Europe/London', cast(nullif({{ expr }}, '') as timestamp)) as timestamp)
{%- endmacro %}

{% macro epoch_s_to_utc(expr) -%}
    cast(to_timestamp(cast({{ expr }} as bigint)) as timestamp)
{%- endmacro %}

{% macro epoch_ms_to_utc(expr) -%}
    cast(epoch_ms(cast({{ expr }} as bigint)) as timestamp)
{%- endmacro %}

{#
  Money is always an exact decimal, never a float: 0.1 + 0.2 must equal 0.3 when you are
  reconciling a ledger. 38 digits with 8 decimal places covers satoshis and large fiat.
#}
{% macro money(expr) -%}
    cast(nullif({{ expr }}, '') as decimal(38, 8))
{%- endmacro %}

{% macro to_bool(expr) -%}
    cast(nullif({{ expr }}, '') as boolean)
{%- endmacro %}

{% macro utc_naive(expr) -%}
    {#- DATETIME columns: UTC by the application's convention, stored with no zone. -#}
    cast(nullif({{ expr }}, '') as timestamp)
{%- endmacro %}
