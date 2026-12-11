{{ config(severity='error', store_failures=true, tags=['tier1', 'reconciliation']) }}
-- Tier 1. Incremental fact tables must hold the same rows and amounts as the source.
select * from {{ ref('rpt_source_reconciliation') }}
where source_rows <> mart_rows or source_amount <> mart_amount
