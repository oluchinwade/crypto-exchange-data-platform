-- Current balances, valued in GBP at the extract cut-off. Rebuilt in full each run: the
-- source is a full extract and the table is small.
with latest as (
    select
        s.*,
        a.customer_key,
        a.is_internal,
        cur.currency_code,
        cast(b.extracted_through as timestamp) as balance_at
    from {{ ref('stg_oltp__balance_snapshots') }} as s
    inner join {{ ref('int_accounts') }} as a on a.account_id = s.account_id
    inner join {{ ref('int_currencies') }} as cur on cur.currency_id = s.currency_id
    inner join {{ source('oltp', 'batches') }} as b on b.batch_id = s._batch_id
    where s.is_current
),

valued as (
    {{ with_gbp_conversion('latest', 'total_balance', 'currency_code', 'balance_at') }}
)

select
    balance_snapshot_id,
    account_id,
    customer_key,
    is_internal,
    currency_code,
    available_amount,
    reserved_amount,
    withdraw_reserved_amount,
    total_balance,
    amount_gbp as total_balance_gbp,
    rate_freshness_bucket,
    balance_at,
    updated_at
from valued
