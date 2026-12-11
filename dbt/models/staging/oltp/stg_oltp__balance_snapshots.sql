-- Every nightly delivery of the balances table, typed, with a hash of the business columns.
-- The current state is the latest delivery; comparing hashes between deliveries finds
-- balance changes even when updated_at was not bumped (see int_balance_changes).
select
    cast(balance_snapshot_id as bigint) as balance_snapshot_id,
    cast(account_id as bigint) as account_id,
    cast(currency_id as integer) as currency_id,
    {{ money('available_amount') }} as available_amount,
    {{ money('reserved_amount') }} as reserved_amount,
    {{ money('withdraw_reserved_amount') }} as withdraw_reserved_amount,
    {{ money('lend_reserved_amount') }} as lend_reserved_amount,
    {{ money('borrow_collateral_reserved_amount') }} as borrow_collateral_reserved_amount,
    {{ money('borrowed_amount') }} as borrowed_amount,
    {{ money('available_amount') }} + {{ money('reserved_amount') }}
    + {{ money('withdraw_reserved_amount') }} + {{ money('lend_reserved_amount') }}
    + {{ money('borrow_collateral_reserved_amount') }} as total_balance,
    {{ utc_ts('inserted_at') }} as created_at,
    {{ utc_ts('updated_at') }} as updated_at,
    md5(concat_ws(
        '|', account_id, currency_id, available_amount, reserved_amount,
        withdraw_reserved_amount, lend_reserved_amount,
        borrow_collateral_reserved_amount, borrowed_amount
    )) as row_hash,
    _batch_id,
    _batch_id = (select max(_batch_id) from {{ source('oltp', 'balance_snapshots') }}) as is_current
from {{ source('oltp', 'balance_snapshots') }}
