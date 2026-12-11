{{ config(severity='error', store_failures=true, tags=['tier1', 'ml']) }}
-- Tier 1. A feature row for as_of_date D may only use events from before D. Any row
-- that used a later event would let the model see the future during training.
select
    customer_key,
    as_of_date,
    feature_max_event_at
from {{ ref('ml_customer_features_daily') }}
where feature_max_event_at >= cast(as_of_date as timestamp)
