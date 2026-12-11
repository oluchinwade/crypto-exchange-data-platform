-- Balance reconciliation: every balance the source reports must equal the sum of every
-- live ledger entry for that account and currency. Credits add, debits and fees subtract;
-- soft-deleted entries no longer count. A break means a change was lost, duplicated or mis-merged, so the Tier 1 test on this
-- model blocks the build.
with ledger as (
    select
        account_id,
        currency_code,
        sum(delta) as ledger_balance
    from {{ ref('int_ledger_movements') }}
    group by all
),

balances as (
    select
        s.account_id,
        cur.currency_code,
        s.total_balance
    from {{ ref('stg_oltp__balance_snapshots') }} as s
    inner join {{ ref('int_currencies') }} as cur on cur.currency_id = s.currency_id
    where s.is_current
)

select
    coalesce(b.account_id, l.account_id) as account_id,
    coalesce(b.currency_code, l.currency_code) as currency_code,
    coalesce(l.ledger_balance, 0) as ledger_balance,
    coalesce(b.total_balance, 0) as reported_balance,
    coalesce(b.total_balance, 0) - coalesce(l.ledger_balance, 0) as difference,
    coalesce(b.total_balance, 0) = coalesce(l.ledger_balance, 0) as is_reconciled
from balances as b
full outer join ledger as l using (account_id, currency_code)
