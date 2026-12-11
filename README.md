# Crypto Exchange Data Platform

An end-to-end data platform for a fictional regulated crypto exchange, built to production habits: ingestion from several kinds of source, dbt models with deliberate materialisation and test choices, personal data protection and the right to erasure, schema change detection, a semantic layer, point-in-time ML features, and an AI agent with evaluations by category.

Everything runs locally on DuckDB with one command and no accounts. Snowflake is the documented production target.

Built by Pearl Nwade.

## Quick start

You need `make` and [uv](https://docs.astral.sh/uv/). On a Mac: `brew install uv`. uv installs the right Python for you.

```bash
make demo            # about a minute: generate data, play two nights, build and test
make dashboard       # http://localhost:8501
make test            # fast tests
make test-pipeline   # end-to-end tests against the built warehouse
make help            # everything else
```

`make demo` plays two real nights. Night 1 loads the first extract and builds everything. Night 2 brings what real sources bring: a breaking column rename and a new column (Flyway V10 and V11), trades reversed weeks later through corrections in the ledger, a new transaction type that is not in its lookup table yet, duplicate ledger rows soft-deleted, late updates to old rows, hard deletes with and without a signal, a CDC connector replay, and balances changed without their timestamp. The incremental build absorbs all of it, and at the end every one of 12,755 balances still reconciles to the ledger to the penny, and every one of 150,507 completed movements matches its ledger entries.

The source database is shaped like a real exchange's: a ledger behind every balance, lookup ids instead of names, one trade row with both sides on it against an internal market maker, a separate table for each money rail, lifecycles recorded as flags, sub-accounts and compliance reviews ([ADR-0009](docs/decisions/0009-source-schema-modelled-on-a-real-exchange.md)).

## Architecture

```mermaid
flowchart LR
    subgraph Sources
        PG[(Production Postgres<br/>CDC, incremental,<br/>append-only, full extract,<br/>snapshots)]
        API[Market data API<br/>prices, FX]
        EV[Product event stream<br/>JSONL]
        PS[Partner data share<br/>Parquet]
        CRM[CRM export]
    end
    subgraph Warehouse["Warehouse (DuckDB, Snowflake in production)"]
        RAW[raw<br/>text + load metadata<br/>restricted]
        STG[staging<br/>types, UTC, dedup,<br/>deletes, pseudonymised]
        MART[marts<br/>incremental facts,<br/>dimensions, snapshots,<br/>reconciliation]
        ML[ml<br/>point-in-time features]
        SEM[semantic layer<br/>MetricFlow]
    end
    PG & API & EV & PS & CRM -->|loader: control files,<br/>contracts, idempotent| RAW
    RAW --> STG --> MART --> ML
    MART --> SEM
    SEM --> DASH[Streamlit dashboard]
    SEM --> NB[Notebook]
    SEM --> AG[AI agent + evals]
    ML --> NB
    FW[Flyway history /<br/>PR migrations] -.->|schema change alerts| SLACK[Slack / PR comment]
    AF[Airflow] -.->|nightly, backfill| RAW
```

## What each part shows

| Area | Where | Docs |
|---|---|---|
| Realistic source data with 38 kinds of deliberate problem, listed row by row | `generator/`, `data/seeds/_manifest.json` | [seed-data.md](docs/seed-data.md) |
| Raw loading: control files, contracts, all-or-nothing nights, idempotency | `loader/` | [raw-loading.md](docs/raw-loading.md) |
| Staging per extraction pattern, UTC from five time formats, pseudonymisation, masking, right to erasure | `dbt/models/staging`, `privacy/` | [staging-and-pii.md](docs/staging-and-pii.md) |
| Materialisation per model with its reason; incremental by change log; snapshots; rate freshness on every GBP conversion | `dbt/models/marts` | [materialisation-guide.md](docs/materialisation-guide.md) |
| Risk-based tests in three tiers; balance to ledger, ledger to source, source to mart and settlement reconciliation | `dbt/tests`, `tests/` | [test-strategy.md](docs/test-strategy.md), [test-catalogue.md](docs/test-catalogue.md) |
| Schema change detection: Flyway path and PR path | `schema_watch/`, `.github/workflows/schema-change.yml` | [schema-change-detection.md](docs/schema-change-detection.md) |
| One definition per metric, shared by dashboard, notebook and agent; Snowflake semantic views generated from it | `dbt/models/semantic`, `semantic/`, `dashboard/` | [semantic-layer-and-dashboard.md](docs/semantic-layer-and-dashboard.md) |
| Point-in-time features with a leakage test; churn notebook | `dbt/models/ml`, `notebooks/` | [data-science.md](docs/data-science.md) |
| Agent over the semantic layer only; guardrails; evals by category with regression detection | `agent/` | [agent-and-evals.md](docs/agent-and-evals.md) |
| Airflow DAGs, environments, CI/CD, runbook, cost | `airflow/`, `.github/workflows/` | [operations.md](docs/operations.md) |
| Data dictionary: every column classified for personal data; CI fails on an unclassified column | `governance/` | [staging-and-pii.md](docs/staging-and-pii.md) |

## Build status

| Phase | Scope | Status |
|---|---|---|
| 1 | Repo setup, seed generator, DuckDB target, `make demo` | Done |
| 2 | Raw loading with load metadata and idempotency | Done |
| 3 | Staging: types, dedup, deletes, PII tagging, pseudonymisation, erasure | Done |
| 4 | Intermediate and marts, materialisation choices, snapshots | Done |
| 5 | Test strategy and reconciliation | Done |
| 6 | Schema change detection | Done |
| 7 | Semantic layer and dashboard | Done |
| 8 | Data science layer | Done |
| 9 | Agent, guardrails and evals | Done (live eval run needs an API key) |
| 10 | Airflow orchestration, environments, CI/CD | Done |
| 10b | Source schema reworked to match a real exchange (ledger, rails, lookups, reviews) | Done |
| 11 | Snowflake target with Terraform | Next |
| 12 | Stack provisions, source playbook and docs | |
| 13 | Improvement review | |
| 14 | Interview pack | |

## Decision records

- [0001 DuckDB by default, Snowflake as the production target](docs/decisions/0001-duckdb-default-snowflake-target.md)
- [0002 Seed data that imitates real extraction patterns](docs/decisions/0002-realistic-extraction-patterns.md)
- [0003 Conversions carry a rate freshness tag](docs/decisions/0003-rate-freshness-tags.md)
- [0004 Raw lands as text; contracts are checked at load](docs/decisions/0004-raw-as-text-with-contracts.md)
- [0005 Incremental models follow the change log, not timestamps](docs/decisions/0005-incremental-by-log-sequence-number.md)
- [0006 The agent reads only the semantic layer and logs outside the warehouse](docs/decisions/0006-agent-read-only-and-separate-log.md)
- [0007 Right to erasure removes identity and keeps transactions](docs/decisions/0007-erasure-keeps-transactions.md)
- [0008 CI builds everything on DuckDB and computes slim selection for Snowflake](docs/decisions/0008-ci-builds-everything-on-duckdb.md)
- [0009 A source schema modelled on how a real exchange stores its data](docs/decisions/0009-source-schema-modelled-on-a-real-exchange.md)

## Repository layout

```
generator/      seed data generator          loader/        raw loader and schema contracts
dbt/            dbt project                  governance/    data dictionary and model specs
privacy/        right to erasure             schema_watch/  schema change detection
semantic/       semantic layer client        dashboard/     Streamlit app
agent/          AI agent and evals           notebooks/     churn model notebook
airflow/        Astro project (DAGs)         scripts/       generators and the demo summary
source_db/      Flyway migrations            tests/         Python tests
docs/           guides and decision records
```

## Licence

MIT
