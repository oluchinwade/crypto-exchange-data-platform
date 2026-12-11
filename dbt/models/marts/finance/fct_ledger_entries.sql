{{
    config(
        materialized='incremental',
        incremental_strategy='merge',
        unique_key='transaction_id',
        on_schema_change='append_new_columns'
    )
}}
-- The ledger, one row per entry, with names instead of ids and the nested JSON flattened.
-- Soft-deleted entries stay, flagged, so an audit can see what was reversed and when.
-- Full refresh: dbt build --full-refresh --select fct_ledger_entries

select
    transaction_id,
    unique_id,
    parent_unique_id,
    account_id,
    customer_key,
    is_internal,
    transaction_type_id,
    transaction_type,
    is_unknown_type,
    credit_currency,
    credit_value,
    debit_currency,
    debit_value,
    fee_currency,
    fee_value,
    reference_type,
    reference_id,
    order_id,
    pair_symbol,
    cost_per_coin,
    has_raw_info_mismatch,
    is_deleted,
    event_at,
    cast(event_at as date) as event_date,
    _lsn as source_lsn
from {{ ref('int_ledger_entries') }}
{% if is_incremental() %}
    where _lsn > (select coalesce(max(source_lsn), 0) from {{ this }})
{% endif %}
