-- Every account, including sub-accounts, with its owner.
select
    account_id,
    customer_key,
    is_sub_account,
    account_type,
    label,
    is_internal,
    internal_type,
    is_closed,
    created_at
from {{ ref('int_accounts') }}
