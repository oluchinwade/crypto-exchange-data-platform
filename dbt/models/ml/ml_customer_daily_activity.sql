{{ config(materialized='ephemeral') }}
-- One row per customer per day with activity, the building block for every feature.
with trades as (
    select
        customer_key,
        trade_date as activity_date,
        count(*) as trades,
        sum(quote_amount_gbp) as volume_gbp,
        count(distinct base_asset) as assets_traded,
        max(traded_at) as last_event_at
    from {{ ref('fct_trade_legs') }}
    where not is_internal and not is_busted
    group by all
),

deposits as (
    select
        customer_key,
        deposit_date as activity_date,
        sum(amount_gbp) as deposits_gbp,
        max(completed_at) as last_event_at
    from {{ ref('fct_deposits') }}
    where status = 'completed' and not is_internal
    group by all
),

withdrawals as (
    select
        customer_key,
        withdrawal_date as activity_date,
        sum(amount_gbp) as withdrawals_gbp,
        max(completed_at) as last_event_at
    from {{ ref('fct_withdrawals') }}
    where status = 'completed' and not is_internal
    group by all
)

select
    customer_key,
    activity_date,
    coalesce(t.trades, 0) as trades,
    coalesce(t.volume_gbp, 0) as volume_gbp,
    coalesce(t.assets_traded, 0) as assets_traded,
    coalesce(d.deposits_gbp, 0) as deposits_gbp,
    coalesce(w.withdrawals_gbp, 0) as withdrawals_gbp,
    greatest(t.last_event_at, d.last_event_at, w.last_event_at) as last_event_at
from trades as t
full outer join deposits as d using (customer_key, activity_date)
full outer join withdrawals as w using (customer_key, activity_date)
