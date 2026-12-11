-- depends_on: {{ ref('fct_trade_legs') }}, {{ ref('fct_orders') }}, {{ ref('fct_deposits') }}
-- depends_on: {{ ref('fct_withdrawals') }}, {{ ref('fct_fees') }}, {{ ref('fct_balances') }}
-- depends_on: {{ ref('fct_ledger_entries') }}, {{ ref('fct_internal_transfers') }}
-- depends_on: {{ ref('ml_customer_features_daily') }}, {{ ref('ml_churn_training') }}, {{ ref('dim_customers') }}
{{ config(severity='error', tags=['tier1', 'finance']) }}
-- Tier 1. Money columns must be exact decimals. A float cannot represent 0.1 exactly, so
-- ledgers built on floats drift and stop reconciling.
select
    table_schema,
    table_name,
    column_name,
    data_type
from information_schema.columns
where
    table_schema in ('marts', 'ml')
    and (
        column_name like '%amount%' or column_name like '%balance%'
        or column_name like '%gbp%' or column_name like '%_value'
        or column_name in ('price', 'quantity', 'cost_per_coin')
    )
    and (data_type like 'FLOAT%' or data_type like 'DOUBLE%' or data_type = 'REAL')
