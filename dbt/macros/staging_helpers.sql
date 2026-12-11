{#
  Deduplication patterns for each extraction pattern (see docs/source-playbook.md).
#}

{# CDC: drop replayed events (same _lsn twice), then keep the latest change per key by
   _lsn. Never order by updated_at: the application clock can skew, the log cannot. #}
{% macro cdc_latest(relation, pk) -%}
    select * from (
        select * from {{ relation }}
        qualify row_number() over (partition by _lsn order by _loaded_at, _row_number) = 1
    )
    qualify row_number() over (
        partition by {{ pk }} order by cast(_lsn as bigint) desc
    ) = 1
{%- endmacro %}

{# Incremental batch: the latest batch wins, and exact duplicates in one extract collapse. #}
{% macro batch_latest(relation, pk) -%}
    select * from {{ relation }}
    qualify row_number() over (
        partition by {{ pk }} order by _batch_id desc, updated_at desc, _row_number
    ) = 1
{%- endmacro %}

{# Full snapshot or full extract: only the latest delivery describes the current state. #}
{% macro latest_delivery(relation) -%}
    select * from {{ relation }}
    where _batch_id = (select max(_batch_id) from {{ relation }})
{%- endmacro %}

{# Keys present in the latest primary-key extract. A row missing from it was hard-deleted
   in the source, even though the incremental extract never said so. #}
{% macro latest_keys(relation, pk) -%}
    select distinct cast({{ pk }} as bigint) as {{ pk }} from {{ relation }}
    where _batch_id = (select max(_batch_id) from {{ relation }})
{%- endmacro %}

{# A column added or renamed by a migration does not exist in older raw data. Select it
   if the raw table has it, otherwise null, so models work before and after the change. #}
{% macro column_or_null(relation, column, type='varchar') -%}
    {#- At parse time there is no warehouse to inspect, so assume the column exists. -#}
    {%- if not execute -%}
        {{ return(column) }}
    {%- endif -%}
    {%- set cols = adapter.get_columns_in_relation(relation) | map(attribute='name') | map('lower') | list -%}
    {%- if column | lower in cols -%}
        {{ column }}
    {%- else -%}
        cast(null as {{ type }})
    {%- endif -%}
{%- endmacro %}

{# Incremental input: the whole relation on a full build, otherwise only rows whose log
   sequence number is beyond the highest one already in this model. #}
{% macro incremental_changes(relation, lsn_column) -%}
    (select * from {{ relation }}{% if is_incremental() %} where {{ lsn_column }} > (select coalesce(max(source_lsn), 0) from {{ this }}){% endif %})
{%- endmacro %}
