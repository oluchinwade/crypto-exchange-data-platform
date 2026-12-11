{{ config(materialized='view') }}
-- Money in and out of the exchange, across every rail, in one shape. Each rail has its own
-- table and its own idea of status; this normalises them to pending, under_review,
-- completed, failed, declined or deleted. Internal transfers are not here: they move money
-- between accounts on the exchange, not in or out of it.
with movements as (
    select
        'bank_deposit' as movement_type,
        'deposit' as direction,
        'bank' as rail,
        bank_deposit_id as source_id,
        account_id,
        currency_id,
        is_currency_missing,
        amount,
        cast(0 as decimal(38, 8)) as fee_amount,
        method,
        case when is_deleted then 'deleted' else status end as status,
        created_at,
        completed_at,
        _lsn
    from {{ ref('stg_oltp__bank_deposits') }}
    union all
    select
        'crypto_deposit' as movement_type,
        'deposit' as direction,
        'crypto' as rail,
        crypto_deposit_id as source_id,
        account_id,
        currency_id,
        false as is_currency_missing,
        amount,
        0 as fee_amount,
        'crypto_network' as method,
        case when is_deleted then 'deleted' else status end as status,
        inserted_at as created_at,
        credited_at as completed_at,
        _lsn
    from {{ ref('stg_oltp__crypto_deposits') }}
    union all
    select
        'onramp_deposit' as movement_type,
        'deposit' as direction,
        'onramp' as rail,
        onramp_deposit_id as source_id,
        credited_account_id as account_id,
        currency_id,
        false as is_currency_missing,
        amount,
        0 as fee_amount,
        'card_onramp' as method,
        'completed' as status,
        transaction_at as created_at,
        created_at as completed_at,
        0 as _lsn
    from {{ ref('stg_oltp__onramp_partner_deposits') }}
    union all
    select
        'bank_withdrawal' as movement_type,
        'withdrawal' as direction,
        'bank' as rail,
        bank_withdrawal_id as source_id,
        account_id,
        currency_id,
        false as is_currency_missing,
        amount,
        0 as fee_amount,
        'bank_transfer' as method,
        case when is_deleted then 'deleted' else status end as status,
        created_at,
        completed_at,
        _lsn
    from {{ ref('stg_oltp__bank_withdrawals') }}
    union all
    select
        'crypto_withdrawal' as movement_type,
        'withdrawal' as direction,
        'crypto' as rail,
        crypto_withdrawal_id as source_id,
        account_id,
        currency_id,
        false as is_currency_missing,
        amount,
        fee_amount,
        'crypto_network' as method,
        case
            when is_deleted then 'deleted' when status in ('reserved', 'sending', 'sent')
                then 'pending'
            else status
        end as status,
        inserted_at as created_at,
        completed_at,
        _lsn
    from {{ ref('stg_oltp__crypto_withdrawals') }}
),

ledger_times as (
    -- The completion time from the ledger, for rows whose own timestamp is missing.
    select
        reference_type,
        reference_id,
        min(event_at) as ledger_at
    from {{ ref('stg_oltp__account_transactions') }}
    where not is_deleted
    group by 1, 2
)

select
    m.movement_type || ':' || m.source_id as movement_id,
    m.movement_type,
    m.direction,
    m.rail,
    m.source_id,
    m.account_id,
    a.customer_key,
    a.is_internal,
    -- A missing currency on a fiat deposit is repaired from the customer's fiat currency.
    coalesce(cur.currency_code, a.fiat_currency) as currency_code,
    m.is_currency_missing as is_currency_repaired,
    m.amount,
    m.fee_amount,
    m.method,
    m.status,
    m.created_at,
    coalesce(m.completed_at, case when m.status = 'completed' then lt.ledger_at end) as completed_at,
    m.status = 'completed' and m.completed_at is null as is_completion_time_repaired,
    coalesce(m.completed_at, lt.ledger_at, m.created_at) as effective_at,
    m._lsn
from movements as m
left join {{ ref('int_currencies') }} as cur on cur.currency_id = m.currency_id
left join {{ ref('int_accounts') }} as a on a.account_id = m.account_id
left join ledger_times as lt
    on lt.reference_type = m.movement_type and lt.reference_id = m.source_id
