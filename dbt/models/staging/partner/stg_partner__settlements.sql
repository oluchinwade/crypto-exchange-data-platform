-- Parquet from the payment partner arrives typed, so staging only renames and dedups.
select
    settlement_id,
    partner_reference,
    merchant_reference,
    currency as currency_code,
    cast(gross_amount as decimal(38, 8)) as gross_amount,
    cast(fee_amount as decimal(38, 8)) as fee_amount,
    cast(net_amount as decimal(38, 8)) as net_amount,
    cast(settled_at as timestamp) as settled_at,
    settlement_date
from {{ source('partner', 'settlements') }}
qualify row_number() over (partition by settlement_id order by _loaded_at desc) = 1
