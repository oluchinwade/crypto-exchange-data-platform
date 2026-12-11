# Staging and personal data (Phase 3)

Staging turns raw text into typed, deduplicated, current-state tables, and it is where direct personal data stops.

## One pattern per extraction method

| Pattern | Macro | Logic |
|---|---|---|
| CDC | `cdc_latest` | Drop replayed events (same `_lsn` twice), then keep the latest change per key **by `_lsn`**. Never by `updated_at`: the application clock can skew (the seeds contain 335 such changes), the database log cannot. Deletes become `is_deleted = true`. |
| Incremental by `updated_at` | `batch_latest` + `latest_keys` | Latest batch wins; exact duplicate rows collapse. A row missing from the latest primary-key extract was hard-deleted in the source with no signal: `is_hard_deleted = true`. `deleted_at` gives `is_soft_deleted`. |
| Append-only | none | Rows are written once; a row delivered twice collapses on its key. |
| Full extract (balances) | none | Every delivery is kept with a row hash, so changes are found by comparing hashes (`int_balance_changes`), not by trusting `updated_at`. |
| Full snapshot | `latest_delivery` | The latest delivery is the current state. History comes from comparing deliveries (fee tiers, Phase 4). |

## Shaping a real exchange schema

Staging is also where the source's own habits are undone, once, so no model downstream has to know about them ([ADR-0009](decisions/0009-source-schema-modelled-on-a-real-exchange.md)).

- **Lookup ids.** Side, status, KYC level, review status and ledger transaction type arrive as integers. `stg_oltp__lookups` puts every lookup table in one place. Joins to it are always left joins with an `unknown_<id>` fallback, because a new id can reach the data before its lookup row does (it does on 30 November).
- **Lifecycles as flags.** Crypto deposits and withdrawals have no status column, only a boolean and a timestamp per step. Staging derives one status from the most advanced step, and flags rows whose flags contradict each other.
- **Nested JSON.** The ledger's `additional_info` is camelCase JSON written by more than one service. Every key is read as optional; where a second copy disagrees, the parsed column wins and the row is flagged.
- **Odd names.** `preferredFiatCurrencyId` (an ORM default) becomes `preferred_fiat_currency_id`.
- **Sub-accounts.** `customer_key` is made from the primary account id, so a sub-account rolls up to its owner everywhere.

Columns added or renamed by migrations are read with `column_or_null`, so models work before and after the change.

## Types and time

- Money is `DECIMAL(38, 8)`, never a float. A Tier 1 test fails the build if any money column in the marts or ML layer is floating point. That test caught a real bug while building: DuckDB returns a `DOUBLE` from decimal division, so the GBP conversion rate is now cast back to `DECIMAL(38, 12)`.
- Every timestamp is stored in UTC without a zone. Each source format has its own macro: Postgres text with `+00`, DATETIME columns that are UTC by the application's convention but carry no zone, the legacy service's London time with an offset, the KYC vendor's London time **with no offset** (converted from Europe/London, so BST is handled), epoch seconds from the market API and epoch milliseconds from CDC. The two no-zone formats look identical and mean different things, which is why each has its own macro. The warehouse session time zone is UTC.

## Personal data

| Where | What is there |
|---|---|
| `raw` | Everything, as delivered. Restricted schema (on Snowflake: only the loader, compliance and data protection roles). |
| `restricted.restricted_customer_pii` | The only model with direct identifiers. A view, so there is no second copy. |
| `restricted.customer_contacts_masked` | Contact details masked by role: analysts see `****@example.org`, compliance sees the real value. The `mask_pii` macro does this on DuckDB; on Snowflake it is a masking policy (Phase 11). |
| `staging` and everything after | No direct identifiers. `customer_key` (salted SHA-256 of the customer's primary account id), `email_key` (salted SHA-256 of the normalised email, for CRM matching) and `age_band_at_signup` instead of date of birth. A corporate customer's company name and registration number stop in raw too. |

**Classification.** Every column of every model carries `pii` (direct, indirect, none) and `sensitivity` (high, medium, low) from one data dictionary, `governance/column_registry.yml`. `scripts/build_dbt_properties.py` writes them into the model YAML, and CI fails if any model has a column that is not classified. A Tier 1 test fails the build if a direct-identifier column name appears in staging, marts, ML or the semantic layer.

**Salt.** `PII_HASH_SALT` comes from the environment. The default is for local development only; production uses a secret, so a key cannot be reversed by hashing guessed customer ids.

## Right to erasure

```bash
make erase CUSTOMER_ID=42
```

`privacy/erase.py` overwrites the customer's direct identifiers in raw, deletes their CRM contact and product events, scrubs the email key from the snapshot, and logs the erasure by `customer_key` in `ops.erasure_log`. The rebuild then excludes them from the data science tables.

Transactions are **kept**, under the pseudonymised key only. A regulated exchange has a legal obligation to keep transaction records for anti-money-laundering purposes, which is a lawful basis to retain them; the person can no longer be identified from them inside the warehouse.

`tests/test_pipeline.py::test_erasure_removes_a_customer_everywhere` erases a customer on a copy of the warehouse, rebuilds, then searches **every text column of every table** for their email and national ID, and checks their transactions are still there and their ML features are gone.

Landing files on disk are outside the warehouse. In production they sit in a bucket with a short retention period, and the loader re-applies `ops.erasure_log` after every load, so a reload cannot undo an erasure.
