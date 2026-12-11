-- 5-minute candles from the market data API. A candle's close price is only known when
-- the candle ends, so observed_at is the end of the candle, not its start. Using the start
-- would let a conversion see a price up to 5 minutes before it existed.
select
    asset_code,
    quote_currency,
    {{ epoch_s_to_utc('open_time') }} as candle_opened_at,
    {{ epoch_s_to_utc('open_time') }} + interval 5 minute as observed_at,
    cast(close as decimal(38, 8)) as close_price,
    cast(volume as decimal(38, 8)) as volume
from {{ source('market', 'prices') }}
qualify row_number() over (partition by asset_code, open_time order by _loaded_at desc) = 1
