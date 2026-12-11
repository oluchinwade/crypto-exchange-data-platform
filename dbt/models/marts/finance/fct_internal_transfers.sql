-- Transfers between accounts on the exchange. A transfer to the customer's own sub-account
-- moves nothing in or out of the business, so it is flagged and excluded from flows.
with transfers as (
    select
        t.*,
        s.customer_key as sender_customer_key,
        r.customer_key as recipient_customer_key,
        cur.currency_code,
        coalesce(t.review_completed_at, t.initiated_at) as effective_at
    from {{ ref('stg_oltp__internal_transfers') }} as t
    inner join {{ ref('int_accounts') }} as s on s.account_id = t.sender_account_id
    inner join {{ ref('int_accounts') }} as r on r.account_id = t.recipient_account_id
    inner join {{ ref('int_currencies') }} as cur on cur.currency_id = t.currency_id
),

converted as (
    {{ with_gbp_conversion('transfers', 'amount', 'currency_code', 'effective_at') }}
)

select
    transfer_id,
    sender_customer_key,
    recipient_customer_key,
    sender_customer_key = recipient_customer_key as is_own_account_transfer,
    currency_code,
    amount,
    amount_gbp,
    reversed_amount,
    status,
    is_anonymous,
    is_under_review,
    review_item_id,
    initiated_at,
    cast(effective_at as date) as transfer_date,
    rate_type,
    rate_freshness_bucket
from converted
