with latest as (
    {{ cdc_latest(source('oltp', 'bank_deposits'), 'bank_deposit_id') }}
)

select
    cast(bank_deposit_id as bigint) as bank_deposit_id,
    cast(account_id as bigint) as account_id,
    cast(nullif(currency_id, '') as integer) as currency_id,
    nullif(currency_id, '') is null as is_currency_missing,
    {{ money('amount') }} as amount,
    method,
    external_reference,
    status,
    {{ utc_ts('created_at') }} as created_at,
    {{ utc_ts('updated_at') }} as updated_at,
    {{ utc_ts('completed_at') }} as completed_at,
    _op = 'delete' as is_deleted,
    cast(_lsn as bigint) as _lsn,
    _batch_id
from latest
