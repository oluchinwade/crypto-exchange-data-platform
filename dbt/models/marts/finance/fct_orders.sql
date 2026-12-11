{{
    config(
        materialized='incremental',
        incremental_strategy='merge',
        unique_key='order_id',
        on_schema_change='append_new_columns'
    )
}}
-- One row per customer order, current state, with lookup ids resolved to names.
-- Full refresh: dbt build --full-refresh --select fct_orders

select
    order_id,
    account_id,
    customer_key,
    is_internal,
    pair_symbol,
    side,
    order_type,
    quantity,
    limit_price,
    filled_quantity,
    cast(case when quantity > 0 then filled_quantity / quantity end as decimal(10, 6)) as fill_ratio,
    status,
    is_deleted,
    created_at,
    updated_at,
    _lsn as source_lsn
from {{ ref('int_orders') }}
{% if is_incremental() %}
    where _lsn > (select coalesce(max(source_lsn), 0) from {{ this }})
{% endif %}
