{{ config(severity='error', store_failures=true, tags=['tier1', 'reconciliation']) }}
-- Tier 1. Every completed deposit, withdrawal and trade must have its ledger entries, and
-- every ledger entry that points at a movement must find it.
select * from {{ ref('rpt_ledger_to_source_reconciliation') }}
where reconciliation_status <> 'matched'
