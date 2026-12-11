select
    cast(review_audit_id as bigint) as review_audit_id,
    cast(review_item_id as bigint) as review_item_id,
    nullif(updated_by, '') as updated_by,
    description,
    cast(new_review_status_id as integer) as new_review_status_id,
    {{ utc_naive('inserted_at') }} as changed_at
from {{ source('oltp', 'review_audits') }}
qualify row_number() over (partition by review_audit_id order by _loaded_at desc) = 1
