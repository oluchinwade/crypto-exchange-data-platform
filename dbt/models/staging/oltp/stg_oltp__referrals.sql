select
    cast(referral_id as bigint) as referral_id,
    {{ pseudonymise('referrer_account_id') }} as referrer_customer_key,
    {{ pseudonymise('referred_account_id') }} as referred_customer_key,
    {{ utc_ts('created_at') }} as created_at
from {{ source('oltp', 'referrals') }}
qualify row_number() over (partition by referral_id order by _loaded_at desc) = 1
