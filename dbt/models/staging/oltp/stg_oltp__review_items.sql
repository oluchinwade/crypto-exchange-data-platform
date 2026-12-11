-- Compliance review items. The application copies the type and status names onto the row;
-- the ids are the source of truth. DATETIME columns are UTC with no zone.
with latest as (
    {{ batch_latest(source('oltp', 'review_items'), 'review_item_id') }}
)

select
    cast(review_item_id as bigint) as review_item_id,
    cast(review_item_type_id as integer) as review_item_type_id,
    review_item_type_name,
    cast(review_status_id as integer) as review_status_id,
    review_status_name,
    {{ utc_naive('inserted_at') }} as opened_at,
    {{ utc_naive('updated_at') }} as updated_at
from latest
