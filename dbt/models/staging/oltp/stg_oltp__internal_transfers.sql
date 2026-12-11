-- Transfers between accounts on the exchange: to the customer's own sub-account or to
-- another customer. There is no status column; status comes from the review fields and the
-- reversed amount.
with latest as (
    {{ cdc_latest(source('oltp', 'internal_transfers'), 'transfer_id') }}
),

typed as (
    select
        cast(transfer_id as bigint) as transfer_id,
        cast(sender_account_id as bigint) as sender_account_id,
        cast(recipient_account_id as bigint) as recipient_account_id,
        {{ money('amount') }} as amount,
        cast(currency_id as integer) as currency_id,
        {{ to_bool('anonymous') }} as is_anonymous,
        {{ to_bool('under_review') }} as is_under_review,
        {{ utc_ts('placed_under_review_at') }} as placed_under_review_at,
        {{ utc_ts('review_completed_at') }} as review_completed_at,
        cast(nullif(review_item_id, '') as bigint) as review_item_id,
        {{ money('total_reversed_amount') }} as reversed_amount,
        {{ utc_ts('initiated_at') }} as initiated_at,
        {{ utc_ts('updated_at') }} as updated_at,
        _op = 'delete' as is_deleted,
        cast(_lsn as bigint) as _lsn,
        _batch_id
    from latest
)

select
    *,
    case
        when reversed_amount >= amount then 'reversed'
        when reversed_amount > 0 then 'partially_reversed'
        when is_under_review and review_completed_at is null then 'under_review'
        else 'completed'
    end as status
from typed
