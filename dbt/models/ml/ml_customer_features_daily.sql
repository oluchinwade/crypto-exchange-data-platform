-- Point-in-time customer features: one row per customer per as_of_date.
--
-- Every feature for as_of_date D is built only from activity strictly before D (the
-- window is "N preceding to 1 preceding" day rows), so a model trained on these rows
-- never sees the future. feature_max_event_at records the latest event any feature used;
-- a test fails the build if it is ever on or after as_of_date.
--
-- The same model feeds training (all dates) and scoring (the latest date), so the
-- feature definitions exist exactly once.
with dates as (
    select cast(d as date) as as_of_date
    from range(date '2026-09-08', date '2026-12-02', interval 1 day) as t (d)
),

customers as (
    -- Internal accounts, and customers who exercised their right to erasure, are excluded
    -- from data science.
    select
        customer_key,
        signup_date,
        region,
        signup_channel,
        age_band_at_signup
    from {{ ref('dim_customers') }}
    where
        not is_internal
        and customer_key not in (select customer_key from {{ ref('erased_customers') }})
),

grid as (
    select
        c.customer_key,
        c.signup_date,
        d.as_of_date
    from customers as c
    inner join dates as d on d.as_of_date > c.signup_date
),

daily as (
    select
        g.customer_key,
        g.signup_date,
        g.as_of_date,
        coalesce(a.trades, 0) as trades,
        coalesce(a.volume_gbp, 0) as volume_gbp,
        coalesce(a.deposits_gbp, 0) as deposits_gbp,
        coalesce(a.withdrawals_gbp, 0) as withdrawals_gbp,
        a.last_event_at
    from grid as g
    left join {{ ref('ml_customer_daily_activity') }} as a
        on a.customer_key = g.customer_key and a.activity_date = g.as_of_date
),

windowed as (
    select
        customer_key,
        as_of_date,
        date_diff('day', signup_date, as_of_date) as days_since_signup,
        sum(trades) over w7 as trades_7d,
        sum(trades) over w30 as trades_30d,
        sum(volume_gbp) over w7 as volume_gbp_7d,
        sum(volume_gbp) over w30 as volume_gbp_30d,
        sum(deposits_gbp) over w30 as deposits_gbp_30d,
        sum(withdrawals_gbp) over w30 as withdrawals_gbp_30d,
        max(case when trades > 0 then as_of_date end) over w_all as last_trade_date,
        max(last_event_at) over w_all as feature_max_event_at
    from daily
    window
        w7 as (partition by customer_key order by as_of_date rows between 7 preceding and 1 preceding),
        w30 as (partition by customer_key order by as_of_date rows between 30 preceding and 1 preceding),
        w_all as (partition by customer_key order by as_of_date rows between unbounded preceding and 1 preceding)
)

select
    w.customer_key,
    w.as_of_date,
    c.region,
    c.signup_channel,
    c.age_band_at_signup,
    w.days_since_signup,
    coalesce(trades_7d, 0) as trades_7d,
    coalesce(trades_30d, 0) as trades_30d,
    cast(coalesce(volume_gbp_7d, 0) as decimal(38, 2)) as volume_gbp_7d,
    cast(coalesce(volume_gbp_30d, 0) as decimal(38, 2)) as volume_gbp_30d,
    cast(coalesce(deposits_gbp_30d, 0) as decimal(38, 2)) as deposits_gbp_30d,
    cast(coalesce(withdrawals_gbp_30d, 0) as decimal(38, 2)) as withdrawals_gbp_30d,
    date_diff('day', last_trade_date, w.as_of_date) as days_since_last_trade,
    feature_max_event_at
from windowed as w
inner join customers as c using (customer_key)
