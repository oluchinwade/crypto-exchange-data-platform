# ADR-0007: Right to erasure removes identity and keeps transactions

Status: accepted, 11 December 2026

## Context

GDPR gives customers the right to erasure. A regulated exchange also has a legal obligation to keep transaction records for anti-money-laundering purposes.

## Decision

Erasure overwrites direct identifiers in raw (the only place they are stored), deletes CRM contacts and product events, scrubs derived identifiers from snapshots, excludes the customer from data science tables, and records the erasure by pseudonymised key. Transactions are kept under the pseudonymised key, which no longer links to a person anywhere in the warehouse. The loader re-applies every recorded erasure after each load.

## Consequences

- A test searches every text column in the warehouse after an erasure and finds nothing.
- Landing files need a short retention period in production; the loader's re-application covers reloads in the meantime.
- Legal should confirm the retention basis for each data type; the workflow makes each category's handling explicit.
