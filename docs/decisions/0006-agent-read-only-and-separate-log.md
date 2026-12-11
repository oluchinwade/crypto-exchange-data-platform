# ADR-0006: The agent reads only the semantic layer and logs outside the warehouse

Status: accepted, 11 December 2026

## Context

An AI agent with SQL access can be talked into querying anything it can reach, and a log table in the warehouse would need write access.

## Decision

The agent's only data tool is the semantic layer, on a read-only connection with row and time limits. Requests for personal data, writes or raw tables are refused before any model call. Answers are submitted in a structured form and checked for anything that looks like personal data. Run logs and eval results go to a separate operational store (`warehouse/agent_ops.duckdb`).

## Consequences

- No prompt can reach personal data, because no tool can.
- The agent cannot answer questions the semantic layer does not model. That is intended: new questions become new metric definitions, reviewed like any other change.
- Evals can score answers objectively, by category.
