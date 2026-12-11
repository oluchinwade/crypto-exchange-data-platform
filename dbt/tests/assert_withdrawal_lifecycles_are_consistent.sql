{{ config(severity='warn', tags=['tier2', 'source_quality']) }}
-- Tier 2. Crypto withdrawals whose flags contradict each other (completed = true with no
-- completed_at). Kept and repaired from the ledger time downstream; the warning makes the
-- application bug visible.
select
    crypto_withdrawal_id,
    is_completed,
    completed_at
from {{ ref('stg_oltp__crypto_withdrawals') }}
where has_impossible_state
