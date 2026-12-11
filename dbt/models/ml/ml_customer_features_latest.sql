{{ config(materialized='view') }}
-- Scoring view: the same feature definitions as training, as of the latest date.
select *
from {{ ref('ml_customer_features_daily') }}
where as_of_date = (select max(as_of_date) from {{ ref('ml_customer_features_daily') }})
