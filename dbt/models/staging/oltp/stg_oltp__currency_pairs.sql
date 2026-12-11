with latest as (
    {{ latest_delivery(source('oltp', 'currency_pairs')) }}
)

select
    cast(currency_pair_id as integer) as currency_pair_id,
    symbol as pair_symbol,
    cast(base_currency_id as integer) as base_currency_id,
    cast(quote_currency_id as integer) as quote_currency_id,
    {{ to_bool('active') }} as is_active,
    cast(tick_size as decimal(38, 8)) as tick_size
from latest
