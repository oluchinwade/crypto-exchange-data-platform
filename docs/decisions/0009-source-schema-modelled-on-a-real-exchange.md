# ADR-0009: A source schema modelled on how a real exchange stores its data

Status: accepted, 11 December 2026

## Context

The first source schema was tidy: one row per trade per customer, one deposits table, one withdrawals table, a status column on everything and a wallets table that matched a simple sum of activity. It was easy to model, which was the problem. A reviewer who has worked with a real exchange database would see straight away that it was invented.

The new schema follows patterns that are common across production exchange databases. Every table and column name is generic, and nothing identifies any company or its partners.

## Decision

The source database now follows the patterns that make real exchange data hard to model:

| Pattern | In the source | How the warehouse handles it |
|---|---|---|
| Ids, not names | Order side, order status, KYC level, review status and ledger transaction type are integer ids with small lookup tables | `stg_oltp__lookups` unions every lookup; joins are always left joins with an `unknown_<id>` fallback, because ids appear in the data before their lookup row does |
| One trade row, two sides | A trade row carries maker and taker accounts, orders, fees and the maker rebate | `int_trade_legs` splits it into a maker leg and a taker leg; customer metrics use the customer's leg only |
| A market maker on the other side | Every customer trade is against an internal market maker account | `is_internal` on every fact; customer metrics exclude internal and staff accounts |
| A ledger | Every balance movement is a row in `account_transactions` with credit, debit and fee, a type id, a reference and nested JSON | Balances reconcile to the ledger, not to a sum of business events; every completed movement must find its ledger entries and the reverse |
| Corrections in the ledger | A reversed trade leaves the trade row untouched; reversal rows point at it | The reversed trade is found from the ledger, and the reversal's log sequence number is counted so the incremental fact picks it up |
| Separate money rails | Bank deposits, bank withdrawals, crypto deposits, crypto withdrawals, card on-ramp purchases and internal transfers are separate tables | `int_money_movements` normalises them into one shape with one status vocabulary |
| Lifecycles as flags | Crypto rails record each step as a boolean and a timestamp (confirmed, credited, sent, failed, under review) with no status column | Status is derived in staging from the most advanced step; contradictory flags are flagged, not dropped |
| Sub-accounts | A customer can open sub-accounts; on-ramp purchases can credit one | `customer_key` comes from the primary account, so everything rolls up to the owner |
| Compliance reviews | Large or risky movements are held; a review item, its flags and an audit trail of status changes are written | `fct_reviews` links each review to what was held, why, who decided and how long it took |
| Messy naming and types | A camelCase column from an ORM, DATETIME columns in UTC with no zone next to text timestamps with offsets, nested JSON written by two services | Renamed and typed once, in staging |
| Several reserved buckets | A balance row has available, reserved for orders, reserved for withdrawals and columns for products not modelled | Total balance sums every bucket |

Margin, lending, staking and OTC exist in real exchanges but are out of scope. Their balance columns are kept at zero and documented, so the model does not pretend they do not exist.

## Consequences

- The warehouse is harder to build and much closer to what a data team actually inherits. Every pattern above has a test that proves it is handled.
- The reconciliations are stronger: a balance must equal its live ledger entries exactly, and every completed movement must have its ledger entries. After two incremental nights both hold for every row.
- The repository stays safe to publish: names are generic and no company's internal design is reproduced.
