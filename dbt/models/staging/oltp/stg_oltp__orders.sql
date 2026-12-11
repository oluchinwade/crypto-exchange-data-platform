with latest as (
    {{ cdc_latest(source('oltp', 'orders'), 'order_id') }}
)

select
    order_id,
    cast(account_id as bigint) as account_id,
    cast(currency_pair_id as integer) as currency_pair_id,
    cast(order_side_id as integer) as order_side_id,
    order_type,
    {{ money('quantity') }} as quantity,
    {{ money('price') }} as limit_price,
    {{ money('filled_quantity') }} as filled_quantity,
    cast(order_status_type_id as integer) as order_status_type_id,
    {{ utc_ts('created_at') }} as created_at,
    {{ utc_ts('updated_at') }} as updated_at,
    _op = 'delete' as is_deleted,
    cast(_lsn as bigint) as _lsn,
    {{ epoch_ms_to_utc('_commit_ts') }} as _committed_at,
    _batch_id
from latest
