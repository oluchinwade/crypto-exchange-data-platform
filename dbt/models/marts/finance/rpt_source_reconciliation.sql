-- Source to mart reconciliation: the incremental facts must hold exactly the rows and
-- amounts that staging (a live view over the raw extract) says exist. A difference means
-- an incremental run missed or double-applied a change.
{% set checks = [
    ('trade_legs', 'int_trade_legs', 'fct_trade_legs', 'quote_amount', 'true'),
    ('orders', 'stg_oltp__orders', 'fct_orders', 'quantity', 'not is_deleted'),
    ('ledger_entries', 'stg_oltp__account_transactions', 'fct_ledger_entries', 'credit_value', 'not is_deleted'),
] %}

{% for name, stg, fct, amount, live in checks %}
    select
        '{{ name }}' as entity,
        (select count(*) from {{ ref(stg) }}) as source_rows,
        (select count(*) from {{ ref(fct) }}) as mart_rows,
        (select coalesce(sum({{ amount }}), 0) from {{ ref(stg) }} where {{ live }}) as source_amount,
        (select coalesce(sum({{ amount }}), 0) from {{ ref(fct) }} where {{ live }}) as mart_amount
    {% if not loop.last %}union all{% endif %}
{% endfor %}
