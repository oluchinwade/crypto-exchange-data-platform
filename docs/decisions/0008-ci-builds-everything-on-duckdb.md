# ADR-0008: CI builds everything on DuckDB and computes slim selection for Snowflake

Status: accepted, 11 December 2026

## Context

Slim CI (`state:modified+` with `--defer`) saves money on a cloud warehouse by building only what a change touches and reading everything else from production. A fresh DuckDB file in CI has no production relations to defer to.

## Decision

CI runs the full two-night demo build on DuckDB (under a minute), plus the end-to-end tests. On pull requests it also downloads the production manifest from the last green main build, lists the `state:modified+` selection and re-runs its tests. On Snowflake, the same selection with `--defer` is the build.

## Consequences

- Every pull request is tested against the whole platform, including both nights.
- The slim selection is exercised in CI, so switching to Snowflake changes a flag, not the workflow.
