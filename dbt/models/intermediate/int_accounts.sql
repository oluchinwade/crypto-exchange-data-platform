{{ config(materialized='view') }}
-- Every account with its owner and whether it is internal (market maker or staff, which
-- includes all of a staff member's sub-accounts). The customer's fiat currency comes from
-- the primary account's profile.
select
    a.account_id,
    a.customer_account_id,
    a.customer_key,
    a.is_sub_account,
    a.account_type,
    a.label,
    a.created_at,
    a.is_soft_deleted or a.is_hard_deleted as is_closed,
    i.internal_type,
    i.internal_type is not null as is_internal,
    cur.currency_code as fiat_currency
from {{ ref('stg_oltp__accounts') }} as a
left join {{ ref('stg_oltp__internal_accounts') }} as i on i.account_id = a.customer_account_id
left join {{ ref('stg_oltp__account_profiles') }} as p on p.account_id = a.customer_account_id
left join {{ ref('int_currencies') }} as cur on cur.currency_id = p.preferred_fiat_currency_id
