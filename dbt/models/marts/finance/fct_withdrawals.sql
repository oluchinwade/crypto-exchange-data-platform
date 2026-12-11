-- Every withdrawal, across bank and crypto rails, valued in GBP. A table rebuilt each run,
-- for the same reason as fct_deposits.

with withdrawals as (
    select * from {{ ref('int_money_movements') }} where direction = 'withdrawal'
),

converted as (
    {{ with_gbp_conversion('withdrawals', 'amount', 'currency_code', 'effective_at') }}
)

select
    movement_id as withdrawal_id,
    movement_type,
    rail,
    source_id,
    account_id,
    customer_key,
    is_internal,
    currency_code,
    amount,
    amount_gbp,
    fee_amount,
    cast(round(fee_amount * gbp_per_unit, 2) as decimal(38, 2)) as fee_amount_gbp,
    status,
    status = 'deleted' as is_deleted,
    is_completion_time_repaired,
    created_at,
    completed_at,
    cast(effective_at as date) as withdrawal_date,
    rate_type,
    rate_observed_at,
    rate_age_minutes,
    rate_freshness_bucket
from converted
