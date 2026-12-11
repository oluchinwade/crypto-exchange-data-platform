# ADR-0005: Incremental models follow the change log, not timestamps

Status: accepted, 11 December 2026

## Context

Incremental models usually filter on `updated_at > max(updated_at)`. In this source, application clocks skew (some changes have an earlier `updated_at` than the version before), and some code paths do not bump `updated_at` at all.

## Decision

CDC tables carry the Postgres log sequence number (`_lsn`). Staging keeps the latest change per key by `_lsn`; fact tables store the highest `source_lsn` behind each row and process only rows beyond it on the next run. The daily aggregate rebuilds only the dates touched by changed trades, found from the same log. Deleted rows are kept with a flag rather than removed.

## Consequences

- No lookback window to tune, and nothing missed by clock skew. A trade reversed three weeks after it executed corrects its day.
- A Tier 1 test recomputes the daily table in full to prove the selective rebuild is right.
- Tables without CDC need other methods (primary-key extracts, row hashes), documented per pattern.
