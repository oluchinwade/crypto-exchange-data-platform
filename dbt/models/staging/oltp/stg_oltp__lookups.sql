-- Every small id-to-name lookup table from the source, in one place, from the latest
-- snapshot. A new id that appears in the data before its lookup row exists is the reason
-- joins to this model are always left joins with an 'unknown_<id>' fallback.
{% set lookups = ['order_sides', 'order_status_types', 'transaction_types', 'kyc_levels', 'review_statuses'] %}
{% for name in lookups %}
    select
        '{{ name }}' as lookup_type,
        cast(id as integer) as id,
        name
    from {{ source('oltp', name) }}
    where _batch_id = (select max(_batch_id) from {{ source('oltp', name) }})
    {% if not loop.last %}union all{% endif %}
{% endfor %}
