# ADR-0003: Conversions carry a rate freshness tag

Status: accepted, 11 December 2026 (implemented in Phase 4)

## Context

Amounts are converted to GBP for reporting: EUR and USD deposits through FX rates, crypto through market prices. The rate used is not always current. The market data API has outages, and FX markets close from Friday 22:00 to Sunday 22:00 UTC, so a Saturday conversion uses Friday's rate. A report that silently mixes current and day-old rates misleads finance and regulators.

## Decision

- Every converted amount records the rate used, when that rate was observed (`rate_observed_at`), its age in minutes (`rate_age_minutes`), and a freshness bucket: `present`, `hour`, `day` or `stale`.
- Rates are looked up as of the transaction time: the latest rate observed at or before it, never a later one.
- The bucket thresholds live in a dbt seed, `rate_freshness_buckets`, not in SQL. The lower bound is inclusive and the upper bound exclusive, so every age falls into exactly one bucket. A `rate_type` column lets FX and crypto have different thresholds without a code change.

| Bucket | Age of rate |
|---|---|
| present | under 5 minutes |
| hour | 5 to 60 minutes |
| day | 1 to 24 hours |
| stale | 24 hours or more |

- The seed data is built so every bucket occurs: 5-minute crypto prices with outages of 35 minutes, 50 minutes, 6 hours and 30 hours, and hourly FX rates on weekdays only.

## Consequences

- Reports can show or filter by freshness, and the data health page can flag a rise in stale conversions.
- Changing a threshold is a one-line change to a CSV, reviewed like any other change.
