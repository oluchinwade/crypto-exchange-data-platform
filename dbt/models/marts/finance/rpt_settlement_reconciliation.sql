-- Bank deposits matched to the payment partner's settlements. Unlike the ledger
-- reconciliation, breaks here are expected business exceptions (the partner missed one,
-- or settled a different amount), so they are reported for finance operations to chase
-- and the test only warns.
with deposits as (
    select
        d.deposit_id,
        b.external_reference,
        d.currency_code,
        d.amount,
        d.completed_at
    from {{ ref('fct_deposits') }} as d
    inner join {{ ref('stg_oltp__bank_deposits') }} as b on b.bank_deposit_id = d.source_id
    where d.movement_type = 'bank_deposit' and d.status = 'completed'
),

settlements as (
    select * from {{ ref('stg_partner__settlements') }}
),

last_settlement as (
    select max(settlement_date) as d from settlements
)

select
    coalesce(d.external_reference, s.merchant_reference) as reference,
    d.deposit_id,
    s.settlement_id,
    d.amount as deposit_amount,
    s.gross_amount as settled_amount,
    d.completed_at,
    s.settlement_date,
    case
        when d.deposit_id is null then 'orphan_settlement'
        when s.settlement_id is null and cast(d.completed_at as date) >= (select d from last_settlement)
            then 'awaiting_settlement'
        when s.settlement_id is null then 'missing_settlement'
        when s.gross_amount <> d.amount then 'amount_mismatch'
        else 'matched'
    end as reconciliation_status
from deposits as d
full outer join settlements as s on s.merchant_reference = d.external_reference
