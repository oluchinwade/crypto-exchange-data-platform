{{
    config(
        materialized='incremental',
        incremental_strategy='append',
        on_schema_change='append_new_columns'
    )
}}
-- Product events are immutable, so new ones are appended. Late events (phones that were
-- offline) can arrive up to 72 hours after they happened, so each run re-reads a 3-day
-- lookback on received_at and keeps only event_ids it has not stored yet.
-- Full refresh: dbt build --full-refresh --select fct_product_events

{% set lookback_days = 3 %}

select
    event_id,
    event_name,
    customer_key,
    anonymous_id,
    occurred_at,
    received_at,
    cast(occurred_at as date) as event_date,
    delivery_delay_minutes,
    received_at - occurred_at >= interval 1 hour as is_late,
    platform,
    app_version,
    pair,
    side,
    currency_code,
    amount
from {{ ref('stg_events__product_events') }}
{% if is_incremental() %}
    where
        received_at > (select max(received_at) - interval {{ lookback_days }} day from {{ this }})
        and event_id not in (select event_id from {{ this }})
{% endif %}
