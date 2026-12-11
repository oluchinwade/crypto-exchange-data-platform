# ADR-0001: DuckDB by default, Snowflake as the production target

Status: accepted, 11 December 2026

## Context

The project has to run for anyone who clones it: a hiring manager, a reviewer, a CI runner. Asking them to create a cloud warehouse account first means most people will never run it. At the same time, the project must show how the platform would run in production, where a regulated exchange would use a managed cloud warehouse.

## Decision

- DuckDB is the default warehouse. It is a single local file, needs no account or server, and `dbt-duckdb` supports the dbt features this project uses.
- Snowflake is a second dbt target, added in Phase 11, with roles, warehouses and masking policies managed by Terraform.
- SQL is written to work on both where practical. Where the two differ (masking policies, semantic views, some incremental strategies), the difference is isolated in macros and documented.
- Connection settings come only from environment variables, so the same `profiles.yml` works locally, in CI and in production with no secrets in the repository.
- Dependencies are pinned in `uv.lock`, so every machine resolves the same versions.

## Consequences

- `make demo` runs end to end in a few minutes with no accounts.
- Some Snowflake-only features (real masking and row access policies, Snowflake semantic views) can only be shown on the Snowflake target. The DuckDB target uses macros that imitate them, and the docs say so plainly.
- DuckDB is single-writer. That is fine for a local demo and for CI, and it is one of the reasons production would use Snowflake.
