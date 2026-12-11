{{ config(severity='warn', tags=['tier2', 'source_quality']) }}
-- Tier 2. A ledger transaction type id that the lookup table does not know yet. The rows
-- are kept (labelled unknown_<id>) so balances still reconcile; the warning asks the
-- source team to add the lookup row, after which the label fixes itself on the next build.
select
    transaction_type_id,
    count(*) as entries,
    min(event_at) as first_seen_at
from {{ ref('fct_ledger_entries') }}
where is_unknown_type
group by 1
