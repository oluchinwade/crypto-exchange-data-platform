with latest as (
    {{ latest_delivery(source('oltp', 'currencies')) }}
)

select
    cast(currency_id as integer) as currency_id,
    symbol as currency_code,
    long_name as currency_name,
    currency_type,
    cast(decimal_places as integer) as decimal_places,
    {{ to_bool('is_active') }} as is_active
from latest
