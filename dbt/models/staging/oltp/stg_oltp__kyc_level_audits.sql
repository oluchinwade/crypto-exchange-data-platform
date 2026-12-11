-- Append-only history of KYC level changes, including manual overrides by staff.
select
    cast(audit_id as bigint) as audit_id,
    cast(account_id as bigint) as account_id,
    {{ pseudonymise('account_id') }} as customer_key,
    cast(kyc_level_id as integer) as kyc_level_id,
    {{ to_bool('override') }} as is_override,
    nullif(override_by, '') as override_by,
    nullif(override_comment, '') as override_comment,
    {{ utc_ts('created_at') }} as created_at
from {{ source('oltp', 'kyc_level_audits') }}
qualify row_number() over (partition by audit_id order by _loaded_at desc) = 1
