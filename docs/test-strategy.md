# Test strategy (Phase 5)

Tests cost money: every test is a query, and on Snowflake every query uses warehouse credits. So tests are spent where a wrong number does real damage, and nowhere else. Every test is listed with its tier and reason in [test-catalogue.md](test-catalogue.md), generated from the dbt manifest.

## Tiers

| Tier | Applies to | Tests | On failure |
|---|---|---|---|
| **1** | Money and regulatory facts: trade legs, the ledger, deposits, withdrawals, fees, balances, customers, compliance reviews, reconciliations, ML leakage | Primary key unique and not null, accepted values on statuses, relationships on key joins, reconciliation to source and to the ledger | `severity: error`: the build stops. Failing rows are stored (`store_failures`) in `dbt_test__audit` for investigation. |
| **2** | Important but not money: orders, accounts, internal transfers, daily aggregates, product events, settlement matching, freshness, source quality | Uniqueness of grain, accepted values, freshness, business exceptions | `severity: warn`: the build continues; the warning shows on the data health page. |
| **3** | Everything else: staging, intermediate, reference tables, reports | **Model contracts** only: column names and types enforced at build time | The model fails to build if its shape changes. No data is scanned. |

Sources have freshness thresholds on `_loaded_at` (warn after 26 hours, error after 50) and schema contracts at load time (Phase 2).

## The reconciliation tests (Tier 1)

These are the tests that prove the platform is right, not just well-formed.

- **Balances reconcile to the ledger.** Every balance the source reports (available plus every reserved bucket) equals the sum of its live ledger entries: credits add, debits and fees subtract, soft-deleted entries no longer count. After two incremental nights, 12,755 of 12,755 balances reconcile to the penny.
- **Every movement has its ledger entries.** Every completed bank, crypto and card deposit, every completed withdrawal and every trade must find its ledger entries, and every ledger entry that points at a movement must find it. 150,507 of 150,507 match.
- **Internal accounts are never customers.** Every market maker and staff account must be flagged in `dim_customers`, or its activity would be counted as customer volume and revenue.
- **Marts reconcile to the source.** Row counts and amount totals in every incremental fact table equal those in staging (a live view over raw). Catches an incremental run that missed or double-applied a change.
- **The daily table matches a full recompute.** Catches a date that was not rebuilt after a late change.
- **No feature leakage, complete label windows, no direct PII in consumer layers, no floating-point money.**

## Business exceptions warn, they do not block

Settlement breaks (a deposit the payment partner did not settle, or settled for a different amount) are real and expected. They are a work queue for finance operations, not a pipeline bug, so they warn. The same goes for source bugs the pipeline already handles: balances changed without `updated_at` being bumped (full extract and hash comparison), a ledger transaction type that the lookup table does not know yet (rows kept and labelled `unknown_<id>`), and crypto withdrawals marked completed with no completion time (time taken from the ledger). Each warning keeps the bug visible to the engineers who own it.

## Cost controls

- **Tests on changed rows only.** Not-null and accepted-values tests on the incremental facts have a `where: source_lsn > {{ var('test_since_lsn', 0) }}` filter. The default (0) tests everything; the nightly run passes the previous high-water mark, so only the night's changes are scanned.
- **Stored failures only on Tier 1**, where someone will investigate them.
- **Tags** (`tier1`, `tier2`, `reconciliation`, `ml`, `privacy`) let CI and Airflow run subsets, and CI runs only the tests downstream of changed models (`state:modified+`, Phase 10).
- **No tests on views that only rename columns.** Their contracts catch shape changes for free.

## Python tests

| Suite | What it proves |
|---|---|
| `tests/test_generator.py` | Seeds are deterministic, money is never written in float notation, every deliberate problem exists, balances reconcile to the ledger and every completed movement has its ledger entry in the source itself |
| `tests/test_loader.py` | Idempotency, all-or-nothing batches, contract enforcement, re-delivery |
| `tests/test_agent.py` | Agent guardrails, tool loop, logging and eval scoring, with a scripted stand-in model |
| `tests/test_pipeline.py` | Reads the manifest of deliberate problems and proves **each one** was handled in the built warehouse; erasure; dashboard; notebook; semantic layer equals the marts |
| `tests/test_airflow_dags.py` | DAGs import cleanly in Airflow 3.1 and have the expected order and settings |

`make test` runs the fast suites; `make test-pipeline` runs the end-to-end suite after `make demo`.

## Bugs these tests caught while building

- The reconciliation test found negative wallet balances in the first version of the seeds: an order fill could be committed a few milliseconds before the order itself. Commits to one row are now strictly ordered, as in a real database.
- The floating-point test found that DuckDB returns `DOUBLE` from decimal division, which had turned the GBP conversion rate into a float.
- The data dictionary check refused a model with three unclassified columns until they were classified.
- The manifest tests found a wallet flagged as "changed without a timestamp bump" whose balance had not actually changed. The generator now only records real changes.
- After the move to a ledger, the balance reconciliation found 13 balances out by exactly £10. They were duplicate referral bonuses that the application had soft-deleted: the reconciliation was still counting them. Soft-deleted ledger entries are now kept for audit but excluded from balances.
- The compliance review fact found three pending reviews that pointed at nothing. The generator only linked a held movement to its review once the review was decided; a real application links it when the movement is held. Fixed at source, and a test now checks every review finds its movement.
- The manifest test for the nested ledger JSON found four rows recorded as "raw copy disagrees" where the rounded price was already a whole number, so the two copies agreed. The generator now records a mismatch only when the values differ.
