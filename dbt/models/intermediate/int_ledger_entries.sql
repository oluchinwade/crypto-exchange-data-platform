{{ config(materialized='view') }}
-- The ledger with names instead of ids. A transaction type that is not in the lookup yet
-- (referral_bonus on 30 November) keeps its rows and is labelled unknown_<id>, so balances
-- still reconcile while the lookup catches up.
select
    l.*,
    coalesce(t.name, 'unknown_' || l.transaction_type_id) as transaction_type,
    t.name is null as is_unknown_type,
    cc.currency_code as credit_currency,
    dc.currency_code as debit_currency,
    fc.currency_code as fee_currency,
    a.customer_key,
    a.is_internal
from {{ ref('stg_oltp__account_transactions') }} as l
left join {{ ref('stg_oltp__lookups') }} as t
    on t.lookup_type = 'transaction_types' and t.id = l.transaction_type_id
left join {{ ref('int_currencies') }} as cc on cc.currency_id = l.credit_currency_id
left join {{ ref('int_currencies') }} as dc on dc.currency_id = l.debit_currency_id
left join {{ ref('int_currencies') }} as fc on fc.currency_id = l.fee_currency_id
left join {{ ref('int_accounts') }} as a on a.account_id = l.account_id
