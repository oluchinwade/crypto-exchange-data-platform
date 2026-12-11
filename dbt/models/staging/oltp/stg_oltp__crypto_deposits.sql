-- Crypto deposits record their lifecycle as flag and timestamp pairs. The status is derived
-- here, in one place, from the most advanced step reached.
with latest as (
    {{ cdc_latest(source('oltp', 'crypto_deposits'), 'crypto_deposit_id') }}
),

typed as (
    select
        cast(crypto_deposit_id as bigint) as crypto_deposit_id,
        cast(account_id as bigint) as account_id,
        cast(currency_id as integer) as currency_id,
        transaction_hash,
        {{ money('amount') }} as amount,
        cast(confirmations as integer) as confirmations,
        {{ to_bool('fully_confirmed_by_wallet') }} as is_fully_confirmed,
        {{ utc_ts('fully_confirmed_by_wallet_at') }} as fully_confirmed_at,
        {{ to_bool('balance_updated') }} as is_credited,
        {{ utc_ts('balance_updated_at') }} as credited_at,
        {{ to_bool('under_review') }} as is_under_review,
        {{ utc_ts('placed_under_review_at') }} as placed_under_review_at,
        {{ utc_ts('review_completed_at') }} as review_completed_at,
        cast(nullif(review_item_id, '') as bigint) as review_item_id,
        {{ to_bool('review_declined') }} as is_review_declined,
        network_type,
        {{ utc_ts('source_created_at') }} as source_created_at,
        {{ utc_ts('inserted_at') }} as inserted_at,
        _op = 'delete' or nullif(deleted_at, '') is not null as is_deleted,
        cast(_lsn as bigint) as _lsn,
        _batch_id
    from latest
)

select
    *,
    case
        when is_review_declined then 'declined'
        when is_credited then 'completed'
        when is_under_review and review_completed_at is null then 'under_review'
        when is_fully_confirmed then 'confirmed'
        else 'pending'
    end as status
from typed
