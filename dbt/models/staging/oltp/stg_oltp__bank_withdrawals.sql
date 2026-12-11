with latest as (
    {{ cdc_latest(source('oltp', 'bank_withdrawals'), 'bank_withdrawal_id') }}
)

select
    cast(bank_withdrawal_id as bigint) as bank_withdrawal_id,
    cast(account_id as bigint) as account_id,
    cast(currency_id as integer) as currency_id,
    {{ money('amount') }} as amount,
    status,
    {{ utc_ts('created_at') }} as created_at,
    {{ utc_ts('updated_at') }} as updated_at,
    {{ utc_ts('completed_at') }} as completed_at,
    _op = 'delete' as is_deleted,
    cast(_lsn as bigint) as _lsn,
    _batch_id
from latest
