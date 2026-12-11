-- depends_on: {{ ref('fct_trade_legs') }}, {{ ref('fct_orders') }}, {{ ref('fct_deposits') }}
-- depends_on: {{ ref('fct_withdrawals') }}, {{ ref('fct_fees') }}, {{ ref('fct_balances') }}
-- depends_on: {{ ref('fct_reviews') }}, {{ ref('dim_customers') }}, {{ ref('stg_oltp__corporates') }}
-- depends_on: {{ ref('ml_customer_features_daily') }}, {{ ref('ml_churn_training') }}
{{ config(severity='error', tags=['tier1', 'privacy']) }}
-- Tier 1. Direct personal data must never reach the staging, marts, ML or semantic layers.
-- Any column with a direct-PII name in those schemas fails the build, and so does a
-- business identifier for a corporate customer (company name, registration number).
select
    table_schema,
    table_name,
    column_name
from information_schema.columns
where
    table_schema in ('marts', 'ml', 'semantic', 'staging')
    and column_name in (
        'first_name', 'last_name', 'email', 'phone', 'date_of_birth',
        'address_line_1', 'postcode', 'national_id', 'city',
        'company_name', 'registration_number'
    )
