{{ config(materialized='ephemeral') }}
select
    o.*,
    coalesce(s.name, 'unknown_' || o.order_side_id) as side,
    coalesce(st.name, 'unknown_' || o.order_status_type_id) as status,
    p.pair_symbol,
    a.customer_key,
    a.is_internal
from {{ ref('stg_oltp__orders') }} as o
left join {{ ref('stg_oltp__lookups') }} as s
    on s.lookup_type = 'order_sides' and s.id = o.order_side_id
left join {{ ref('stg_oltp__lookups') }} as st
    on st.lookup_type = 'order_status_types' and st.id = o.order_status_type_id
left join {{ ref('stg_oltp__currency_pairs') }} as p on p.currency_pair_id = o.currency_pair_id
left join {{ ref('int_accounts') }} as a on a.account_id = o.account_id
