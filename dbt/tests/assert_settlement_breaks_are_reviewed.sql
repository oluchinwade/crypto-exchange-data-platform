{{ config(severity='warn', tags=['tier2', 'reconciliation']) }}
-- Tier 2. Settlement breaks are business exceptions for finance operations to chase,
-- not pipeline failures, so they warn rather than block.
select * from {{ ref('rpt_settlement_reconciliation') }}
where reconciliation_status in ('amount_mismatch', 'missing_settlement', 'orphan_settlement')
