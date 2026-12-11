-- Every deposit, across bank, crypto and card on-ramp rails, valued in GBP when it
-- completed. A table rebuilt each run: three rails with three extraction patterns (CDC,
-- CDC, append-only) would need three watermarks to load incrementally, and the table is
-- small enough that a full rebuild is cheaper than the complexity.

with deposits as (
    select * from {{ ref('int_money_movements') }} where direction = 'deposit'
),

converted as (
    {{ with_gbp_conversion('deposits', 'amount', 'currency_code', 'effective_at') }}
)

select
    movement_id as deposit_id,
    movement_type,
    rail,
    source_id,
    account_id,
    customer_key,
    is_internal,
    currency_code,
    is_currency_repaired,
    amount,
    amount_gbp,
    method,
    status,
    status = 'deleted' as is_deleted,
    created_at,
    completed_at,
    cast(effective_at as date) as deposit_date,
    rate_type,
    rate_observed_at,
    rate_age_minutes,
    rate_freshness_bucket
from converted
