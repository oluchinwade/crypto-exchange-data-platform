# Seed data

The seeds imitate what a data team at a crypto exchange actually receives: two nightly extracts from the production Postgres database, plus four other kinds of source. They are generated, not downloaded, so anyone can recreate them.

```bash
make seeds                      # default: SCALE=small, 5,000 customers
make seeds SCALE=medium         # 50,000 customers
uv run python -m generator --customers 1200 --seed 7 --out /tmp/seeds
```

The same seed and size always give byte-identical files on any machine. A test checks this.

## How the data is made

The generator simulates the exchange change by change rather than writing random rows. Customers sign up, pass or fail KYC, open sub-accounts, deposit by bank transfer, card or crypto, place orders, get filled against the exchange's market maker, pay fees, send money to each other and withdraw. Large or risky movements are held for a compliance review. Every change to every row is recorded with the time it happened. The history is then cut into nightly batches the way each extraction pattern would see it.

Every balance movement is written to a ledger (`account_transactions`) as a credit, a debit and a fee, and balances are kept from the ledger, so nothing goes negative and every reported balance equals the sum of its ledger entries. Two tests prove it in the source itself: balances reconcile to the ledger, and every completed movement has its ledger entry. The warehouse rebuilds both checks in dbt.

The source schema follows the patterns of a real exchange database: lookup ids instead of names, one trade row with both sides on it, separate tables for each money rail, lifecycles recorded as flags and timestamps, sub-accounts, internal accounts and compliance reviews. [ADR-0009](decisions/0009-source-schema-modelled-on-a-real-exchange.md) explains each one. All names are generic.

The exchange launched on 1 September 2026. Batch 1 was extracted just after midnight on 30 November and covers everything before then. Batch 2 was extracted the next night and covers 30 November only.

## Size at the default scale

| File | Pattern | Batch 1 rows | Batch 2 rows |
|---|---|---|---|
| account_transactions (the ledger) | CDC | 153,257 | 3,446 |
| orders | CDC | 109,358 | 2,118 |
| trades | CDC | 61,339 | 1,224 |
| bank_deposits | CDC | 20,553 | 349 |
| crypto_withdrawals | CDC | 12,975 | 229 |
| crypto_deposits | CDC | 12,939 | 237 |
| bank_withdrawals | CDC | 9,818 | 189 |
| internal_transfers | CDC | 2,695 | 57 |
| kyc_checks | incremental | 9,914 | 141 |
| accounts | incremental | 5,060 | 86 |
| account_profiles | incremental | 4,948 | 99 |
| review_items | incremental | 216 | 5 |
| kyc_level_audits | append-only | 5,387 | 62 |
| onramp_partner_deposits | append-only | 2,934 | 63 |
| referrals | append-only | 736 | 7 |
| review_audits, review_flags | append-only | 745 | 8 |
| corporates | append-only | 152 | 2 |
| balance_snapshots | full extract | 12,421 | 12,755 |
| currencies, currency_pairs, fee_tiers, five lookup tables, internal_accounts, flyway history | full snapshot | 58 | 59 |

CDC files hold change events, not rows, so orders has more lines than orders placed: one insert plus an update per fill or cancellation.

Other sources: 103,004 price candles, 3,120 FX rates, 46,784 product events (last 14 days), 9,959 partner settlements and 4,052 CRM contacts.

## Layout

```
data/seeds/
  _manifest.json                    every deliberate problem, row by row
  oltp/batch_001/, oltp/batch_002/  nightly extracts from the production database
    _batch.json                     control file: pattern, row count and SHA-256 per file
    trades.csv, orders.csv, account_transactions.csv, bank_deposits.csv,
    bank_withdrawals.csv, crypto_deposits.csv, crypto_withdrawals.csv,
    internal_transfers.csv                                              CDC
    accounts.csv, account_profiles.csv, kyc_checks.csv, review_items.csv     incremental
    accounts_keys.csv, account_profiles_keys.csv, kyc_checks_keys.csv        primary keys only
    corporates.csv, referrals.csv, kyc_level_audits.csv, review_flags.csv,
    review_audits.csv, onramp_partner_deposits.csv                     append-only
    balance_snapshots.csv                                              full extract
    currencies.csv, currency_pairs.csv, fee_tiers.csv, order_sides.csv,
    order_status_types.csv, transaction_types.csv, kyc_levels.csv,
    review_statuses.csv, internal_accounts.csv, flyway_schema_history.csv  full snapshot
  market/prices.csv                 5-minute crypto candles in USD (external API)
  market/fx_rates.csv               hourly GBP FX rates, weekdays only
  events/received_date=YYYY-MM-DD/events.jsonl    product event stream
  partner_share/settlements/settlement_month=YYYY-MM/part-000.parquet   partner data share
  saas/crm_contacts.csv             HubSpot-style CRM export
```

The control file lets the loader reject a partial or corrupted file before loading it: if the row count or checksum does not match, the file is incomplete.

## Extraction patterns

See [ADR-0002](decisions/0002-realistic-extraction-patterns.md) for why the patterns differ.

| Pattern | Tables | What the file contains |
|---|---|---|
| Log-based CDC | the ledger, trades, orders and every money rail | Every committed change, with `_op` (insert, update, delete), `_lsn` (log sequence number, the true order of changes) and `_commit_ts` (epoch milliseconds) |
| Incremental by `updated_at` | accounts, account_profiles, kyc_checks, review_items | Current state of rows changed since the last run (batch 1 is the initial full load), plus a primary-key-only file of every row that still exists |
| Append-only | corporates, referrals, kyc_level_audits, review_flags, review_audits, onramp_partner_deposits | Rows written once and never changed; each night brings the new ones |
| Full extract | balance_snapshots | Every row, every night, because `updated_at` cannot be trusted |
| Full snapshot | currencies, pairs, fee tiers, lookups, internal accounts, flyway history | Every row of a small table with no timestamps |

## Deliberate problems

Every problem below is in the manifest with the exact rows affected, so tests can prove each one is handled.

| Problem | Where | What a robust pipeline must do |
|---|---|---|
| CDC replay duplicates | trades, batch 2 | The connector restarted and re-sent 25 events. Deduplicate on `_lsn`. |
| Clock skew | orders, bank deposits, bank withdrawals | `updated_at` goes backwards on some changes. Order by `_lsn`, never `updated_at`. |
| Duplicate rows in an extract | account_profiles, batch 1 | Exact duplicate rows. Deduplicate on the primary key. |
| Trades reversed in the ledger | trades, batch 2 | An operations investigation finds erroneous trades weeks after they executed. The trade row never changes; reversal rows in the ledger point at it. Find the reversal in the ledger and correct the past. |
| Late updates | account_profiles, kyc_checks, internal_transfers, batch 2 | A retired fee tier, a compliance re-rating, transfers reversed weeks later. Merge on key, do not append. |
| Unknown lookup id | ledger, batch 2 | A new transaction type (referral bonus) arrives before its lookup row. Keep the rows, label them, warn. |
| Ledger soft deletes | ledger, batch 2 | Duplicate bonus rows soft-deleted by a later update. Keep them for audit; exclude them from balances. |
| Nested JSON | ledger | `additional_info` is camelCase JSON; some rows lack `orderId`; a second copy written by another service sometimes disagrees. Read keys as optional and flag mismatches. |
| Impossible lifecycle states | crypto_withdrawals | `completed = true` with no `completed_at`. Flag it and take the time from the ledger. |
| Soft deletes | accounts, account_profiles, batch 2 | `deleted_at` is set. Keep the row and flag it. |
| Hard deletes with a signal | bank_deposits, batch 2 | Deposits created in error arrive as `_op = delete`. Keep them flagged and exclude them. |
| Hard deletes with no signal | kyc_checks, batch 2 | Rows vanish. Only the primary-key file reveals it. |
| `updated_at` not bumped | balance_snapshots, batch 2 | Balance changed but the timestamp did not. Compare row hashes. |
| Nulls in required fields | account_profiles.residential_country, bank_deposits.currency_id | Required by the business, not the database. Repair where possible (a deposit's currency from the customer's fiat currency), flag otherwise. |
| Timezone mix | profiles, accounts, kyc_checks, CDC files, prices | Five formats: UTC with `+00`, UTC DATETIME with no zone, legacy London time with an offset, the KYC vendor's London time with no offset, epoch seconds. Normalise everything to UTC. |
| Schema change, breaking | crypto_withdrawals, batch 2 | `send_address` renamed to `destination_address` (Flyway V10). Must fail loudly unless the rename is approved in the contract. |
| Schema change, additive | account_profiles, batch 2 | `marketing_opt_in` added (Flyway V11). Log it, do not fail. |
| Snapshot change | fee_tiers, batch 2 | Legacy tier removed, gold taker fee raised. Capture history (SCD Type 2). |
| Late and duplicate events | events | Events up to 72 hours late, retried events with the same `event_id`, lines out of order. |
| Inconsistent event schema | events | Amounts as strings on old Android builds; pairs as `BTC-GBP` on web and `BTC/GBP` in apps. |
| Price feed outages | market/prices | Gaps of 35 minutes, 50 minutes, 6 hours and 30 hours. Drives the rate freshness tags. |
| FX weekend gaps | market/fx_rates | No rates from Friday 22:00 to Sunday 22:00 UTC. |
| Settlement breaks | partner_share | Missing settlements, amount mismatches and orphan settlements. Reconcile, do not assume. |
| CRM matching | saas/crm_contacts | Email case differences, missing customer ids, duplicate contacts. Match on normalised email. |

## Personal data

All personal data is fake. Emails use the reserved `example.com`, `example.org` and `example.net` domains. UK phone numbers use Ofcom's range reserved for drama (07700 900000 to 900999), US numbers use 555-0100 to 555-0199, and national IDs start with `TEST-`.
