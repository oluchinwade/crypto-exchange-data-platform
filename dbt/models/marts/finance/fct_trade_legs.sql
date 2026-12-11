{{
    config(
        materialized='incremental',
        incremental_strategy='merge',
        unique_key='trade_leg_id',
        on_schema_change='append_new_columns'
    )
}}
-- One row per side of each trade (maker leg and taker leg), valued in GBP at execution.
-- Customer metrics use legs where is_internal is false: the other side is the market maker.
-- Incremental on the log sequence number: a bust arrives as a ledger reversal weeks later,
-- which raises source_lsn and merges is_busted over the original row.
-- Full refresh: dbt build --full-refresh --select fct_trade_legs+

{% set changed = incremental_changes(ref('int_trade_legs'), 'source_lsn') %}

with converted as (
    {{ with_gbp_conversion(changed, 'quote_amount', 'quote_currency', 'traded_at') }}
)

select
    trade_leg_id,
    trade_id,
    match_id,
    account_id,
    customer_key,
    is_internal,
    order_id,
    pair_symbol,
    base_asset,
    quote_currency,
    side,
    liquidity,
    quantity,
    price,
    quote_amount,
    amount_gbp as quote_amount_gbp,
    fee_amount,
    cast(round(fee_amount * gbp_per_unit, 2) as decimal(38, 2)) as fee_amount_gbp,
    rebate_amount,
    cast(round(rebate_amount * gbp_per_unit, 2) as decimal(38, 2)) as rebate_amount_gbp,
    is_busted,
    busted_at,
    traded_at,
    cast(traded_at as date) as trade_date,
    gbp_per_unit,
    rate_type,
    rate_observed_at,
    rate_age_minutes,
    rate_freshness_bucket,
    source_lsn,
    _batch_id as source_batch_id
from converted
