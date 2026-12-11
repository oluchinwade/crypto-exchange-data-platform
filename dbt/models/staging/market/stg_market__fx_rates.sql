-- Hourly FX rates quoted as 1 GBP = rate. No rows at weekends: the FX market is closed.
select
    base_currency,
    quote_currency,
    {{ utc_ts('rate_hour') }} as observed_at,
    cast(rate as decimal(18, 6)) as rate
from {{ source('market', 'fx_rates') }}
qualify row_number() over (
    partition by quote_currency, rate_hour order by _loaded_at desc
) = 1
