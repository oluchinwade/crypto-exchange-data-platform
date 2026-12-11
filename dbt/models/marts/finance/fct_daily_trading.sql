{{
    config(
        materialized='incremental',
        incremental_strategy='delete+insert',
        unique_key='trade_date'
    )
}}
-- Daily customer trading by pair. Insert-overwrite by date: each run rebuilds only the
-- dates touched by trade legs that changed since the last run (found from the change log),
-- so a trade reversed weeks later still corrects its day.
-- Full refresh: dbt build --full-refresh --select fct_daily_trading

with changed_dates as (
    select distinct trade_date from {{ ref('fct_trade_legs') }}
    {% if is_incremental() %}
        where source_lsn > (select coalesce(max(max_source_lsn), 0) from {{ this }})
    {% endif %}
),

legs as (
    select l.*
    from {{ ref('fct_trade_legs') }} as l
    inner join changed_dates as d on l.trade_date = d.trade_date
    where not l.is_internal
)

select
    trade_date,
    pair_symbol,
    base_asset,
    quote_currency,
    count(*) filter (where not is_busted) as trades,
    count(distinct customer_key) filter (where not is_busted) as active_traders,
    coalesce(sum(quote_amount_gbp) filter (where not is_busted), 0) as volume_gbp,
    coalesce(sum(fee_amount_gbp - rebate_amount_gbp) filter (where not is_busted), 0)
        as fee_revenue_gbp,
    count(*) filter (where is_busted) as busted_trades,
    count(*) filter (where rate_freshness_bucket = 'stale') as stale_rate_trades,
    max(source_lsn) as max_source_lsn
from legs
group by all
