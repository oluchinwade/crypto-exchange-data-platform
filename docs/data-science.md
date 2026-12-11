# Data science layer (Phase 8)

The `ml` schema gives data scientists features they can trust without rebuilding them.

| Model | Purpose |
|---|---|
| `ml_customer_features_daily` | One row per customer per `as_of_date` (226,483 rows): trades and volume over 7 and 30 days, deposits and withdrawals over 30 days, days since sign-up and since last trade, region, channel, age band |
| `ml_churn_labels` | Churned if the customer traded in the 30 days before `as_of_date` and made no trade (reversed trades excluded) in the next 14 days |
| `ml_churn_training` | Features joined to labels, sampled weekly (11,018 rows, 30% churn) |
| `ml_customer_features_latest` | The same features as of the latest date, for scoring |

## Point-in-time correctness

Every feature for date D is computed from activity **strictly before** D, using window frames that end one day before the row (`rows between N preceding and 1 preceding`). Each row records `feature_max_event_at`, the latest event any of its features used, and a Tier 1 test fails the build if it is ever on or after `as_of_date`.

Labels are only produced when the whole 14-day window is inside the data, so the last two weeks are never labelled "churned" just because the data ends. Another Tier 1 test checks this.

## One definition for training and scoring

Training (`ml_churn_training`) and scoring (`ml_customer_features_latest`) read the same feature model, so a feature cannot be computed one way in training and another way in production.

## Privacy

Only `customer_key` is used. Customers who exercise their right to erasure are excluded from every ML table from the next build.

## Notebook

`notebooks/churn_model.ipynb` trains a logistic regression with a time-based split (train before 1 November, test after: a random split would leak the future), reaching a test ROC AUC of about 0.88. It scores current active customers and reads business metrics from the semantic layer, showing the same November figures as the dashboard. The point is that the data is ready, not the model.
