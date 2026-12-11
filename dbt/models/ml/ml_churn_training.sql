-- Training set for the churn model: features joined to labels on the same as_of_date.
-- Sampled weekly (Mondays) so near-identical consecutive days do not dominate.
select
    f.customer_key,
    f.as_of_date,
    f.days_since_signup,
    f.trades_7d,
    f.trades_30d,
    f.volume_gbp_7d,
    f.volume_gbp_30d,
    f.deposits_gbp_30d,
    f.withdrawals_gbp_30d,
    f.days_since_last_trade,
    f.region,
    f.signup_channel,
    f.age_band_at_signup,
    l.is_churned
from {{ ref('ml_customer_features_daily') }} as f
inner join {{ ref('ml_churn_labels') }} as l using (customer_key, as_of_date)
where dayofweek(f.as_of_date) = 1
