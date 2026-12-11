# ADR-0004: Raw lands as text; contracts are checked at load

Status: accepted, 11 December 2026

## Context

Sources change types and columns without warning. If the loader types data, a changed type breaks the load in a place nobody looks, and the error is hard to read.

## Decision

The raw layer stores every column as text plus load metadata. Types are applied in staging. Each OLTP file is checked against a schema contract (`loader/contracts.yml`) before loading: missing columns reject the night unless an approved rename explains them; new columns are loaded and logged. One transaction covers each night's OLTP extract.

## Consequences

- Loads only fail for structural reasons (missing columns, partial files), and say exactly why.
- A bad value fails in a dbt model, with lineage and tests around it.
- Raw needs more storage than typed tables. On Snowflake, `VARIANT` or text columns compress well and the cost is small next to the debugging time saved.
