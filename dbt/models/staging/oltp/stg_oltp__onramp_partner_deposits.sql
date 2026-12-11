-- Card purchases of crypto through an on-ramp partner. Append-only: the partner writes a
-- row when the purchase settles. Credited to the sub-account if one is named.
select
    cast(onramp_deposit_id as bigint) as onramp_deposit_id,
    partner_transaction_id,
    cast(target_account_id as bigint) as account_id,
    coalesce(cast(nullif(sub_account_id, '') as bigint), cast(target_account_id as bigint))
        as credited_account_id,
    cast(receive_currency_id as integer) as currency_id,
    {{ money('receive_amount') }} as amount,
    cast(fee_currency_id as integer) as fee_currency_id,
    {{ money('fee_amount') }} as partner_fee_amount,
    {{ utc_ts('transaction_date') }} as transaction_at,
    {{ utc_ts('created_at') }} as created_at
from {{ source('oltp', 'onramp_partner_deposits') }}
qualify row_number() over (partition by onramp_deposit_id order by _loaded_at desc) = 1
