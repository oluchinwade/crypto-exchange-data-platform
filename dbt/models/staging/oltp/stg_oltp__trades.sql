-- One row per match, with both sides on it. Trades are never updated in the source; a
-- correction is a reversal in the ledger (see int_trade_legs).
with latest as (
    {{ cdc_latest(source('oltp', 'trades'), 'trade_id') }}
)

select
    cast(trade_id as bigint) as trade_id,
    match_id,
    currency_pair as pair_symbol,
    {{ money('price') }} as price,
    {{ money('quantity') }} as quantity,
    maker_order_id,
    taker_order_id,
    cast(maker_account_id as bigint) as maker_account_id,
    cast(taker_account_id as bigint) as taker_account_id,
    taker_side,
    {{ money('maker_fee') }} as maker_fee,
    cast(maker_fee_currency_id as integer) as maker_fee_currency_id,
    {{ money('maker_reward') }} as maker_reward,
    cast(maker_reward_currency_id as integer) as maker_reward_currency_id,
    {{ money('taker_fee') }} as taker_fee,
    cast(taker_fee_currency_id as integer) as taker_fee_currency_id,
    {{ utc_ts('traded_at') }} as traded_at,
    {{ utc_ts('inserted_at') }} as inserted_at,
    _op = 'delete' as is_deleted,
    cast(_lsn as bigint) as _lsn,
    {{ epoch_ms_to_utc('_commit_ts') }} as _committed_at,
    _batch_id
from latest
