-- Fee revenue by source: trading fees paid by customers, withdrawal fees, and maker rebates
-- paid back to VIP customers (negative revenue). Fees on reversed trades are refunded in the
-- ledger, so they are excluded here.
select
    trade_leg_id as fee_id,
    'trading_fee' as fee_type,
    customer_key,
    quote_currency as currency_code,
    fee_amount as amount,
    fee_amount_gbp as amount_gbp,
    trade_date as fee_date,
    rate_type,
    rate_freshness_bucket
from {{ ref('fct_trade_legs') }}
where not is_internal and not is_busted and fee_amount <> 0
union all
select
    trade_leg_id || '-rebate' as fee_id,
    'maker_rebate' as fee_type,
    customer_key,
    quote_currency as currency_code,
    -rebate_amount as amount,
    -rebate_amount_gbp as amount_gbp,
    trade_date as fee_date,
    rate_type,
    rate_freshness_bucket
from {{ ref('fct_trade_legs') }}
where not is_internal and not is_busted and rebate_amount <> 0
union all
select
    withdrawal_id || '-fee' as fee_id,
    'withdrawal_fee' as fee_type,
    customer_key,
    currency_code,
    fee_amount as amount,
    fee_amount_gbp as amount_gbp,
    withdrawal_date as fee_date,
    rate_type,
    rate_freshness_bucket
from {{ ref('fct_withdrawals') }}
where not is_internal and status = 'completed' and fee_amount <> 0
