select
    cast(review_flag_id as bigint) as review_flag_id,
    cast(review_item_id as bigint) as review_item_id,
    flag,
    {{ utc_ts('inserted_at') }} as flagged_at
from {{ source('oltp', 'review_flags') }}
qualify row_number() over (partition by review_flag_id order by _loaded_at desc) = 1
