-- The KYC vendor sends London local time with no offset, so its timestamps are converted
-- from Europe/London, not cast as if they were UTC (that would be wrong by an hour in BST).
with latest as (
    {{ batch_latest(source('oltp', 'kyc_checks'), 'check_id') }}
),

current_keys as (
    {{ latest_keys(source('oltp', 'kyc_checks_keys'), 'check_id') }}
)

select
    cast(l.check_id as bigint) as check_id,
    cast(l.account_id as bigint) as account_id,
    {{ pseudonymise('l.account_id') }} as customer_key,
    l.provider,
    l.check_type,
    l.status,
    nullif(l.result_reason, '') as result_reason,
    nullif(l.risk_rating, '') as risk_rating,
    nullif(l.reviewed_by, '') as reviewed_by,
    {{ london_naive_to_utc('l.created_at') }} as created_at,
    {{ london_naive_to_utc('l.updated_at') }} as updated_at,
    k.check_id is null as is_hard_deleted
from latest as l
left join current_keys as k on k.check_id = cast(l.check_id as bigint)
