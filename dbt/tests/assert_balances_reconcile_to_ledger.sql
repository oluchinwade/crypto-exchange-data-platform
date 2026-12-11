{{ config(severity='error', store_failures=true, tags=['tier1', 'reconciliation']) }}
-- Tier 1. Every reported balance must equal the sum of its live ledger entries.
select * from {{ ref('rpt_balance_reconciliation') }} where not is_reconciled
