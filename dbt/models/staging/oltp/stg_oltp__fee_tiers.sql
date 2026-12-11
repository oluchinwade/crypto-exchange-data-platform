-- Every nightly snapshot of the fee tiers table, typed. The table has no timestamps, so
-- history comes from comparing deliveries (see int_fee_tier_history).
select
    tier_code,
    tier_name,
    cast(min_30d_volume_gbp as decimal(20, 2)) as min_30d_volume_gbp,
    cast(maker_fee_bps as decimal(6, 2)) as maker_fee_bps,
    cast(taker_fee_bps as decimal(6, 2)) as taker_fee_bps,
    cast(maker_rebate_bps as decimal(6, 2)) as maker_rebate_bps,
    _batch_id
from {{ source('oltp', 'fee_tiers') }}
