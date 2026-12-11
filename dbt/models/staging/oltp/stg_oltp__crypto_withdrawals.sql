-- Crypto withdrawals: lifecycle as flag and timestamp pairs, status derived here.
-- Flyway V10 renamed send_address to destination_address; both names are read.
-- A few rows say completed = true with no completed_at (a source bug): they are flagged,
-- not dropped, and the ledger supplies the time downstream.
with latest as (
    {{ cdc_latest(source('oltp', 'crypto_withdrawals'), 'crypto_withdrawal_id') }}
),

typed as (
    select
        cast(crypto_withdrawal_id as bigint) as crypto_withdrawal_id,
        cast(account_id as bigint) as account_id,
        cast(currency_id as integer) as currency_id,
        coalesce(
            nullif({{ column_or_null(source('oltp', 'crypto_withdrawals'), 'destination_address') }}, ''),
            nullif({{ column_or_null(source('oltp', 'crypto_withdrawals'), 'send_address') }}, '')
        ) as destination_address,
        {{ money('amount') }} as amount,
        {{ money('fee_amount') }} as fee_amount,
        nullif(transaction_hash, '') as transaction_hash,
        priority,
        {{ utc_ts('balance_reserved_at') }} as reserved_at,
        {{ to_bool('send_requested') }} as is_send_requested,
        {{ to_bool('sent') }} as is_sent,
        {{ utc_ts('sent_at') }} as sent_at,
        {{ to_bool('failed') }} as is_failed,
        {{ utc_ts('failed_at') }} as failed_at,
        cast(nullif(failed_error_code, '') as integer) as failed_error_code,
        {{ to_bool('completed') }} as is_completed,
        {{ utc_ts('completed_at') }} as completed_at,
        {{ to_bool('under_review') }} as is_under_review,
        {{ utc_ts('placed_under_review_at') }} as placed_under_review_at,
        {{ utc_ts('review_completed_at') }} as review_completed_at,
        cast(nullif(review_item_id, '') as bigint) as review_item_id,
        {{ to_bool('travel_rule_check_required') }} as is_travel_rule_required,
        network_type,
        {{ utc_ts('inserted_at') }} as inserted_at,
        _op = 'delete' as is_deleted,
        cast(_lsn as bigint) as _lsn,
        _batch_id
    from latest
)

select
    *,
    case
        when is_failed then 'failed'
        when is_completed then 'completed'
        when is_under_review and review_completed_at is null then 'under_review'
        when is_sent then 'sent'
        when is_send_requested then 'sending'
        else 'reserved'
    end as status,
    is_completed and completed_at is null as has_impossible_state
from typed
