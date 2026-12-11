-- Churn label: a customer who traded in the 30 days before as_of_date and makes no
-- trade (not reversed) in the 14 days from as_of_date. Labels are only produced when the full
-- 14-day window is inside the data, so no label is guessed from a window that is cut off.
{% set label_days = 14 %}

with data_end as (
    select max(trade_date) + 1 as d from {{ ref('fct_trade_legs') }}
),

future as (
    select
        f.customer_key,
        f.as_of_date,
        count(t.trade_leg_id) as future_trades
    from {{ ref('ml_customer_features_daily') }} as f
    left join {{ ref('fct_trade_legs') }} as t
        on
            t.customer_key = f.customer_key
            and not t.is_busted
            and t.trade_date >= f.as_of_date
            and t.trade_date < f.as_of_date + {{ label_days }}
    where
        f.trades_30d > 0
        and f.as_of_date + {{ label_days }} <= (select d from data_end)
    group by all
)

select
    customer_key,
    as_of_date,
    as_of_date as label_window_start,
    as_of_date + {{ label_days }} as label_window_end,
    future_trades = 0 as is_churned
from future
