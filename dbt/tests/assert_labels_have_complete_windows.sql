{{ config(severity='error', tags=['tier1', 'ml']) }}
-- Tier 1. A churn label needs its whole 14-day window inside the data; a cut-off window
-- would label active customers as churned.
select *
from {{ ref('ml_churn_labels') }}
where
    label_window_end > (select max(trade_date) + 1 from {{ ref('fct_trade_legs') }})
    or label_window_start < as_of_date
