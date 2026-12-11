# Semantic layer and dashboard (Phase 7)

## One definition per metric

Metrics are defined once in `dbt/models/semantic/_semantic_models.yml` (dbt semantic layer, MetricFlow):

| Metric | Definition |
|---|---|
| `trading_volume_gbp` | GBP value of customer trade legs, reversed trades excluded |
| `trades` | Number of customer trades, reversed trades excluded |
| `active_traders` | Distinct customers with a trade that was not reversed |
| `average_trade_size_gbp` | Ratio: volume / trades |
| `fee_revenue_gbp` | Trading and withdrawal fees, net of maker rebates paid to VIP customers |
| `deposits_gbp`, `withdrawals_gbp` | Completed movements across every rail (bank, crypto, card on-ramp) |
| `net_flows_gbp` | Derived: deposits minus withdrawals |
| `new_customers` | Sign-ups in the period |
| `reviews_opened`, `reviews_declined`, `review_decline_rate`, `median_review_minutes` | Compliance reviews of held movements |

Every customer metric excludes internal accounts. The exchange's market maker is the other side of every customer trade, and staff have accounts too; counting them would double volume and inflate revenue. Trades are modelled as legs (maker and taker), so the customer's leg counts each trade once.

Dimensions include time (day, week, month), pair, asset, side, maker or taker, region, sign-up channel, fee tier, KYC level, KYC risk rating, account type, referral, age band, money rail, review type and rate freshness. Only pseudonymised keys are exposed.

## Every consumer reads the same definitions

`semantic/client.py` asks MetricFlow to compile a metric request into SQL, then runs it on a **read-only** connection with a row cap and a timeout. The dashboard, the notebook and the agent all use it. `tests/test_pipeline.py::test_semantic_layer_matches_the_marts` checks the semantic layer's monthly volume and fee revenue equal direct sums over the marts.

## Snowflake semantic views

On Snowflake, tools such as Cortex Analyst read semantic views. Rather than maintain a second copy of the definitions, `semantic/snowflake_views.py` generates the `CREATE SEMANTIC VIEW` DDL from the dbt semantic manifest into `semantic/snowflake/semantic_views.sql`. CI regenerates it and fails if the committed file is stale. It is applied in Phase 11; the syntax follows Snowflake's documentation but has not been run against a Snowflake account yet.

## Dashboard

```bash
make dashboard     # http://localhost:8501
```

- **Overview:** the eight KPIs for a chosen month with the change on the previous month, daily volume by asset, net flows by month, volume and traders by region. Every figure from the semantic layer.
- **Data health:** loads per night, row counts per table with anomaly flags (a load more than 50% away from the average of previous incremental loads), dbt test results by tier, schema change alerts, ledger, source and settlement reconciliation, and the rate freshness behind every conversion.
- **AI agent:** every question asked, its status, latency and metrics used, and eval accuracy by category.

DuckDB allows one writer at a time, so close the dashboard before `make demo` rebuilds the warehouse. On Snowflake this limitation does not exist.
