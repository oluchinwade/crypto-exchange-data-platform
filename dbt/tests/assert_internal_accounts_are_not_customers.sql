{{ config(severity='error', tags=['tier1', 'finance']) }}
-- Tier 1. Every internal account (market maker, staff) must be flagged in dim_customers,
-- or its activity would be counted as customer revenue and volume.
select i.account_id
from {{ ref('stg_oltp__internal_accounts') }} as i
left join {{ ref('stg_oltp__accounts') }} as a on a.account_id = i.account_id
left join {{ ref('dim_customers') }} as d on d.customer_key = a.customer_key
where d.customer_key is null or not d.is_internal
