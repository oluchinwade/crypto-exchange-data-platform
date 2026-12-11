-- Customers who exercised their right to erasure (from ops.erasure_log, written by
-- privacy/erase.py). Empty until the first erasure; downstream models exclude these keys.
{% set log = adapter.get_relation(database=target.database, schema='ops', identifier='erasure_log') if execute else none %}
{% if log %}
    select
        customer_key,
        erased_at
    from {{ log }}
{% else %}
    select
        cast(null as varchar) as customer_key,
        cast(null as timestamptz) as erased_at
    where false
{% endif %}
