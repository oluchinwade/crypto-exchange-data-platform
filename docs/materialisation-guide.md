# Materialisation guide (Phase 4)

How each model is stored is a cost and correctness decision. Every model records its choice and the reason in its YAML `meta.materialisation_reason`.

## Decision guide

| Choose | When | Here |
|---|---|---|
| **view** | Light logic over a table that already exists; must always be fresh; cheap to recompute | All staging; the restricted PII views (so no second copy of personal data); the ML scoring view |
| **ephemeral** | Small reusable logic used by one or two models, not worth storing | Most intermediate models |
| **table** (drop and recreate) | Small, or logic that changes often, or the source is a full extract anyway, or the inputs have several extraction patterns | `dim_customers`, `dim_accounts`, `dim_currencies`, `dim_fee_tiers`, `fct_balances`, `fct_deposits`, `fct_withdrawals`, `fct_internal_transfers`, `fct_fees`, `fct_reviews`, the reconciliation reports, ML tables |
| **incremental merge** | Large facts whose rows change after they are first written | `fct_trade_legs`, `fct_ledger_entries`, `fct_orders` |
| **incremental append** | Immutable events; duplicates and late arrivals handled at load | `fct_product_events` |
| **insert overwrite by partition** (`delete+insert` on a date) | Large date-grained aggregates where late changes hit past dates | `fct_daily_trading` |
| **snapshot** (SCD Type 2) | History matters and the source keeps only the current row | `snap_customer_profiles`, `snap_kyc_checks` |

## How the incremental models decide what changed

Every CDC change carries the Postgres log sequence number (`_lsn`), which is the true order of changes. Each fact table stores the highest `source_lsn` behind each row; the next run takes only rows with a higher one and merges them on the primary key. This is safer than filtering on `updated_at` (which can skew backwards) and cheaper than a lookback window.

A reversed trade is the hard case. The trade row never changes in the source; the correction is a reversal in the ledger that points at it. So `source_lsn` on a trade leg is the higher of the trade's own `_lsn` and its reversal's. When a reversal arrives, both legs of the old trade come back into the next run and `is_busted` is merged over them.

`fct_daily_trading` rebuilds only the dates touched by trade legs that changed since the last run, found from the same log. A fixed lookback (say three days) would miss the trades reversed on 30 November, which were executed up to three weeks earlier. A Tier 1 test recomputes the table from `fct_trade_legs` and fails if any date disagrees.

The flow facts (`fct_deposits`, `fct_withdrawals`) are tables, not incremental, on purpose. They union three rails with three extraction patterns (two CDC, one append-only), so an incremental version would need a watermark per rail. At this size a rebuild costs less than that complexity; the decision is recorded in each model so it can be revisited when volume grows.

`fct_product_events` appends with a three-day lookback on `received_at`, because phones can deliver events up to 72 hours late, and skips event ids it already has.

## Deletes

| Source signal | Handling |
|---|---|
| CDC `_op = delete` | The row is kept with `is_deleted = true` (status `deleted` on the flow facts). Metrics exclude it. Finance can still see what was removed and when. |
| Ledger soft delete (`deleted_at`) | Kept in `fct_ledger_entries` with `is_deleted`; excluded from balances. |
| Ledger reversal | The reversed movement keeps its row and is flagged (`is_busted`, `reversed_amount`). Nothing is deleted. |
| Soft delete (`deleted_at`) | Kept with `is_soft_deleted`; customers become `is_closed`. |
| Hard delete with no signal | Found from the primary-key extract, kept with `is_hard_deleted`. |
| Right to erasure | Personal data removed; transactions kept under the pseudonymised key (see staging-and-pii.md). |

Keeping deleted rows flagged, rather than physically deleting them, means an incremental merge never needs a delete step, and an audit can always explain why a number changed.

## Full refresh

Every incremental model documents its own path in `meta.full_refresh`, for example:

```bash
cd dbt && dbt build --full-refresh --select fct_trade_legs+
```

Needed after a logic change that affects past rows. The Airflow backfill DAG takes `full_refresh` and `select` parameters.

## Snapshots and the fee tier history

Customers and KYC checks have `updated_at`, so they use dbt's timestamp strategy: a version is valid from when the change happened in the source, not from when the snapshot ran.

Fee tiers have no timestamps. A check-strategy snapshot would stamp each version with the time the snapshot ran, which is meaningless. Instead `int_fee_tier_history` builds Type 2 history from the nightly full snapshots. The honest limitation is written into the model: a change is only known to have happened within the extract window it first appears in.

## Rate freshness

Every GBP conversion (trade legs, deposits, withdrawals, internal transfers, fees, balances) comes from one macro, `with_gbp_conversion`. It joins the latest rate observed **at or before** the transaction (an as-of join; never a later rate), uses the older of the two rates when crypto goes through USD, and tags the result from the `rate_freshness_buckets` seed:

| Bucket | Deposits in the demo |
|---|---|
| present (under 5 minutes) | 7,045 |
| hour | 7,282 |
| day | 1,754 |
| stale (24 hours or more) | 1,822 |

Stale conversions come from weekend FX (the market is closed) and the 30-hour price feed outage. A Tier 2 test warns when more than a quarter of a day's conversions were stale.
