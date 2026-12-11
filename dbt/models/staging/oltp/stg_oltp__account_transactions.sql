-- The ledger. additional_info is nested JSON with camelCase keys, and not every service
-- writes every key, so each one is read as optional. additional_info_raw is a second copy
-- written by another service; where it disagrees with the parsed column, the parsed column
-- wins and the row is flagged.
with latest as (
    {{ cdc_latest(source('oltp', 'account_transactions'), 'transaction_id') }}
)

select
    cast(transaction_id as bigint) as transaction_id,
    unique_id,
    nullif(parent_id, '') as parent_unique_id,
    cast(account_id as bigint) as account_id,
    cast(transaction_type_id as integer) as transaction_type_id,
    cast(nullif(credit_currency_id, '') as integer) as credit_currency_id,
    {{ money('credit_value') }} as credit_value,
    cast(nullif(debit_currency_id, '') as integer) as debit_currency_id,
    {{ money('debit_value') }} as debit_value,
    cast(nullif(fee_currency_id, '') as integer) as fee_currency_id,
    {{ money('fee_value') }} as fee_value,
    nullif(internal_reference, '') as internal_reference,
    split_part(internal_reference, ':', 1) as reference_type,
    try_cast(split_part(internal_reference, ':', 2) as bigint) as reference_id,
    try_cast(cast(nullif(additional_info, '') as json) ->> 'costPerCoin' as decimal(38, 8))
        as cost_per_coin,
    cast(nullif(additional_info, '') as json) ->> 'costPerCoinSymbol' as cost_per_coin_currency,
    cast(nullif(additional_info, '') as json) ->> 'currencyPairSymbol' as pair_symbol,
    cast(nullif(additional_info, '') as json) ->> 'orderId' as order_id,
    nullif(additional_info, '') is not null
    and try_cast(cast(nullif(additional_info_raw, '') as json) ->> 'costPerCoin' as decimal(38, 8))
    is distinct from try_cast(cast(nullif(additional_info, '') as json) ->> 'costPerCoin' as decimal(38, 8))
        as has_raw_info_mismatch,
    {{ utc_ts('event_at') }} as event_at,
    {{ utc_ts('inserted_at') }} as inserted_at,
    {{ utc_ts('deleted_at') }} as deleted_at,
    _op = 'delete' or nullif(deleted_at, '') is not null as is_deleted,
    cast(_lsn as bigint) as _lsn,
    _batch_id
from latest
