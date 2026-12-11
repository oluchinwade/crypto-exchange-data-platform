-- Product events: parse the JSON, normalise the inconsistent fields, drop duplicates.
-- * amount arrives as a string from old Android builds and a number elsewhere: try_cast
--   reads both into an exact decimal.
-- * pairs arrive as BTC-GBP from web and BTC/GBP from the apps: normalised to BTC/GBP.
-- * retried events share an event_id: the first one received is kept.
with parsed as (
    select
        payload ->> 'event_id' as event_id,
        payload ->> 'event_name' as event_name,
        try_cast(payload ->> 'user_id' as bigint) as customer_id,
        payload ->> 'anonymous_id' as anonymous_id,
        {{ utc_ts("payload ->> 'occurred_at'") }} as occurred_at,
        {{ utc_ts("payload ->> 'received_at'") }} as received_at,
        payload -> 'context' ->> 'platform' as platform,
        payload -> 'context' ->> 'app_version' as app_version,
        replace(payload -> 'properties' ->> 'pair', '-', '/') as pair,
        payload -> 'properties' ->> 'side' as side,
        payload -> 'properties' ->> 'currency' as currency_code,
        try_cast(payload -> 'properties' ->> 'amount' as decimal(38, 8)) as amount,
        _loaded_at,
        _row_number
    from {{ source('events', 'product_events') }}
)

select
    event_id,
    event_name,
    case when customer_id is not null then {{ pseudonymise('customer_id') }} end as customer_key,
    anonymous_id,
    occurred_at,
    received_at,
    date_diff('minute', occurred_at, received_at) as delivery_delay_minutes,
    platform,
    app_version,
    pair,
    side,
    currency_code,
    amount
from parsed
qualify row_number() over (partition by event_id order by received_at, _loaded_at, _row_number) = 1
