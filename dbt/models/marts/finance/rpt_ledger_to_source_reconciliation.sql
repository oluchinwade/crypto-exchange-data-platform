-- Every completed movement on a source rail must have its ledger entry, and every ledger
-- entry that points at a movement must find it. Catches a rail and the ledger drifting
-- apart (a deposit marked completed that never credited the customer, or the reverse).
with movements as (
    select
        movement_type as reference_type,
        source_id as reference_id,
        account_id,
        currency_code,
        amount
    from {{ ref('int_money_movements') }}
    where status = 'completed'
    union all
    select
        'trade' as reference_type,
        trade_id as reference_id,
        account_id,
        quote_currency as currency_code,
        quote_amount as amount
    from {{ ref('int_trade_legs') }}
),

ledger as (
    select
        reference_type,
        reference_id,
        account_id,
        count(*) as ledger_entries
    from {{ ref('int_ledger_entries') }}
    where
        reference_type in (
            'bank_deposit', 'bank_withdrawal', 'crypto_deposit',
            'crypto_withdrawal', 'onramp_deposit', 'trade'
        )
        and transaction_type_id not in (9, 10)
    group by all
)

select
    coalesce(m.reference_type, l.reference_type) as reference_type,
    coalesce(m.reference_id, l.reference_id) as reference_id,
    coalesce(m.account_id, l.account_id) as account_id,
    m.amount,
    coalesce(l.ledger_entries, 0) as ledger_entries,
    case
        when m.reference_id is null then 'ledger_without_movement'
        when l.reference_id is null then 'movement_without_ledger'
        else 'matched'
    end as reconciliation_status
from movements as m
full outer join ledger as l
    on
        l.reference_type = m.reference_type and l.reference_id = m.reference_id
        and l.account_id = m.account_id
