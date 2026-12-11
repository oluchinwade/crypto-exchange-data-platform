{{ config(materialized='ephemeral') }}
select
    currency_id,
    currency_code,
    currency_type
from {{ ref('stg_oltp__currencies') }}
