{{ config(severity='error', store_failures=true, tags=['tier1', 'reconciliation']) }}
-- Tier 1. The insert-overwrite daily table must equal a full recompute from the customer
-- trade legs. Catches a day that was not rebuilt after a late change (such as a trade reversal).
with recomputed as (
    select
        trade_date,
        pair_symbol,
        coalesce(sum(quote_amount_gbp) filter (where not is_busted), 0) as volume_gbp,
        count(*) filter (where not is_busted) as trades
    from {{ ref('fct_trade_legs') }}
    where not is_internal
    group by all
)

select
    r.trade_date,
    r.pair_symbol,
    r.volume_gbp,
    d.volume_gbp as daily_volume_gbp
from recomputed as r
full outer join {{ ref('fct_daily_trading') }} as d using (trade_date, pair_symbol)
where r.volume_gbp is distinct from d.volume_gbp or r.trades is distinct from d.trades
