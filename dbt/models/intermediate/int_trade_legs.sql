-- Each trade row has both sides on it. This splits it into one leg per account: the
-- maker leg and the taker leg, each with its own side, fee and rebate. Customer metrics
-- use customer legs only; the market maker's legs are internal.
-- A trade is reversed when the ledger holds a reversal pointing at it. The trade row never
-- changes, so the reversal's log sequence number also counts towards source_lsn: that is
-- what makes the incremental fact pick the reversal up.
with trades as (
    select * from {{ ref('stg_oltp__trades') }}
),

reversals as (
    select
        reference_id as trade_id,
        max(_lsn) as reversal_lsn,
        min(event_at) as busted_at
    from {{ ref('stg_oltp__account_transactions') }}
    where transaction_type_id = 9 and reference_type = 'trade' and not is_deleted
    group by 1
),

legs as (
    select
        trade_id,
        match_id,
        pair_symbol,
        price,
        quantity,
        traded_at,
        _lsn,
        _batch_id,
        'maker' as liquidity,
        maker_account_id as account_id,
        maker_order_id as order_id,
        case taker_side when 'buy' then 'sell' else 'buy' end as side,
        maker_fee as fee_amount,
        maker_fee_currency_id as fee_currency_id,
        maker_reward as rebate_amount
    from trades
    union all
    select
        trade_id,
        match_id,
        pair_symbol,
        price,
        quantity,
        traded_at,
        _lsn,
        _batch_id,
        'taker' as liquidity,
        taker_account_id as account_id,
        taker_order_id as order_id,
        taker_side as side,
        taker_fee as fee_amount,
        taker_fee_currency_id as fee_currency_id,
        0 as rebate_amount
    from trades
)

select
    legs.trade_id || '-' || legs.liquidity as trade_leg_id,
    legs.*,
    p.base_currency_id,
    p.quote_currency_id,
    b.currency_code as base_asset,
    q.currency_code as quote_currency,
    cast(round(legs.quantity * legs.price, 2) as decimal(38, 8)) as quote_amount,
    a.customer_key,
    a.is_internal,
    r.trade_id is not null as is_busted,
    r.busted_at,
    greatest(legs._lsn, coalesce(r.reversal_lsn, 0)) as source_lsn
from legs
inner join {{ ref('stg_oltp__currency_pairs') }} as p on p.pair_symbol = legs.pair_symbol
inner join {{ ref('int_currencies') }} as b on b.currency_id = p.base_currency_id
inner join {{ ref('int_currencies') }} as q on q.currency_id = p.quote_currency_id
inner join {{ ref('int_accounts') }} as a on a.account_id = legs.account_id
left join reversals as r on r.trade_id = legs.trade_id
