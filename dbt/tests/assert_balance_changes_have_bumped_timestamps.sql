{{ config(severity='warn', tags=['tier2', 'source_quality']) }}
-- Tier 2. Reports balances that changed without updated_at changing. This is the source
-- bug that forces a full extract of the balances table; the warning keeps it visible so
-- the engineering team can fix it at source.
select * from {{ ref('int_balance_changes') }} where is_updated_at_not_bumped
