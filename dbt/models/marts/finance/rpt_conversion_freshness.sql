-- How fresh were the rates behind every GBP conversion? Feeds the data health page.
{% set facts = [('trade_legs', 'fct_trade_legs', 'trade_date'), ('deposits', 'fct_deposits', 'deposit_date'),
                ('withdrawals', 'fct_withdrawals', 'withdrawal_date'), ('fees', 'fct_fees', 'fee_date'),
                ('internal_transfers', 'fct_internal_transfers', 'transfer_date')] %}
{% for name, model, date_col in facts %}
    select
        '{{ name }}' as entity,
        {{ date_col }} as activity_date,
        rate_type,
        rate_freshness_bucket,
        count(*) as conversions
    from {{ ref(model) }}
    group by all
    {% if not loop.last %}union all{% endif %}
{% endfor %}
