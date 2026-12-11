{{ config(materialized='ephemeral') }}
-- One signed movement per live ledger row and currency: credits add, debits and fees
-- subtract. Summing these gives every balance. A soft-deleted entry (a duplicate the
-- application removed) no longer counts towards the balance, so it is left out here and
-- kept, flagged, in fct_ledger_entries for audit.
with live as (
    select * from {{ ref('int_ledger_entries') }} where not is_deleted
)

select
    account_id,
    credit_currency as currency_code,
    credit_value as delta,
    transaction_id
from live where credit_currency_id is not null
union all
select
    account_id,
    debit_currency as currency_code,
    -debit_value as delta,
    transaction_id
from live where debit_currency_id is not null
union all
select
    account_id,
    fee_currency as currency_code,
    -fee_value as delta,
    transaction_id
from live where fee_currency_id is not null
