{{ config(materialized='ephemeral') }}
-- One row per customer with their current identity check outcome and risk rating.
-- Hard-deleted checks (duplicates purged at the vendor) are ignored.
select
    account_id,
    max(case when check_type = 'identity' then status end) as identity_status,
    max(case when check_type = 'pep_sanctions' then risk_rating end) as risk_rating
from {{ ref('stg_oltp__kyc_checks') }}
where not is_hard_deleted
group by 1
