# Operations: orchestration, environments, CI/CD and runbook (Phase 10)

## Orchestration (Airflow via Astro CLI)

```bash
make airflow-up      # copies the platform into airflow/include/platform, then astro dev start
make airflow-down
```

Needs Docker Desktop and the Astro CLI (`brew install astro`). The image is Astro Runtime 3.1 (Airflow 3.1). dbt and the platform code run in their own virtual environment inside the image, so their dependencies never conflict with Airflow's.

### `exchange_nightly`

`wait_for_extract >> load_raw >> schema_check >> dbt_build >> sla_check`, scheduled at 01:15 UTC (the extract finishes around 01:12). Trigger a specific night with the `batch_id` parameter.

| Setting | Value | Why |
|---|---|---|
| `max_active_runs` | 1 | Nights must load in order |
| Retries | 2, exponential backoff, 5 to 30 minutes | Transient failures recover without a person; loads are idempotent, so retries are safe |
| Timeouts | 45 minutes per task (1 hour for dbt), 3 hours per run | A hung task fails and alerts instead of blocking the next night |
| Sensor | `mode="reschedule"`, every 5 minutes, up to 2 hours | Waiting for the control file does not hold a worker slot |
| Alerts | `on_failure_callback` posts to Slack if `SLACK_WEBHOOK_URL` is set, always logs | |
| SLA | `sla_check` fails (and alerts) if the data is not ready by 06:00 UTC | Airflow 3 removed task SLAs, so the SLA is an explicit task |

### `exchange_backfill`

Manual, parameterised: `batch_ids` (loaded in order; already loaded nights are skipped), `full_refresh` and `select`. Example: reload both nights and rebuild `fct_trade_legs` and everything downstream from scratch after a logic change.

dbt runs through `BashOperator`. Cosmos would render each model as its own Airflow task, which helps when individual models need retries; with a warehouse-side build that already runs in dependency order, one task is simpler and cheaper to schedule. Switching is a contained change.

## Environments

| Target | Warehouse | Used by |
|---|---|---|
| `dev` | `warehouse/exchange.duckdb` | Local work, `make demo` |
| `ci` | `warehouse/ci.duckdb` | GitHub Actions (`make demo TARGET=ci`) |
| `prod` | `warehouse/prod.duckdb` (Snowflake in Phase 11) | Airflow |

Each target is a separate database, so dev work can never touch prod data. Every setting comes from environment variables (`DBT_TARGET`, `DUCKDB_PATH`, `PII_HASH_SALT`, `SLACK_WEBHOOK_URL`, `ANTHROPIC_API_KEY`); nothing secret is in the repository. See `.env.example`.

## CI/CD (GitHub Actions)

`.github/workflows/ci.yml` on every pull request and push to main:

1. `ruff` and the fast Python tests.
2. The two-night demo build on the CI target: every model, snapshot and test.
3. **Slim CI**: on a pull request, the production manifest from the last green main build is downloaded and `dbt ls --select state:modified+` lists what the change touches; its tests run again. On DuckDB a full build takes under a minute, so CI builds everything for safety; on Snowflake the same selection is what keeps CI cheap.
4. The end-to-end pipeline tests.
5. Generated files are up to date (model YAML from the data dictionary, Snowflake semantic views).
6. `sqlfluff` with the dbt templater.
7. On main, the manifest is kept as the production state for the next pull request.

Separate jobs check the Airflow DAGs import in Airflow 3.1, and run the agent evals when a key is configured. `.github/workflows/schema-change.yml` comments the impact of migration changes on pull requests (Phase 6).

## Observability

The data health page (Phase 7) shows load status, row counts with anomaly flags, test results by tier, schema changes, reconciliation and rate freshness. dbt source freshness thresholds warn at 26 hours and error at 50.

## Cost

- **Incremental models are the main lever.** The five fact tables process only changed rows, found from the change log, so a night costs in proportion to its changes, not the history.
- **Tests on changed rows only**, stored failures only on Tier 1, slim CI on pull requests (see test-strategy.md).
- **Views for staging**: no storage, and nothing recomputed that nobody reads.
- On Snowflake (Phase 11): an extra-small warehouse with auto-suspend at 60 seconds for the nightly build, a separate one for BI, and `query_tag` set per model so cost can be attributed.

## Runbook

| Symptom | Likely cause | What to do |
|---|---|---|
| `load_raw` fails: "checksum does not match the control file" | Partial or corrupted delivery | Nothing was loaded. Ask the source team to re-deliver; re-run the task. |
| `load_raw` fails: "contracted column ... is missing" | Breaking schema change | Read the schema change alert. If the change is intended, add an approved rename or update the contract in `loader/contracts.yml`, adjust staging, release, re-run. |
| Schema change alert, additive | New column | No action needed to keep running. Decide whether to model it. |
| Schema change alert: "edited after it was applied" | Someone changed an applied migration | Escalate to the application team: production and the repository may now disagree. |
| `dbt_build` fails on a Tier 1 test | Wrong data in a money or regulatory table | Do not override. Read the stored failures in `dbt_test__audit`, find the cause (source, load or model), fix, re-run. Downstream models did not build, so reports still show yesterday's correct numbers. |
| Ledger reconciliation breaks | Lost, duplicated or mis-merged changes | Compare `rpt_source_reconciliation`; if staging and marts disagree, run the affected models with `--full-refresh`. |
| Tier 2 warnings | Business exceptions or source quality | Settlement breaks go to finance operations; balance timestamp, unknown lookup id and impossible lifecycle warnings go to the team that owns that service. |
| `sla_check` fails | The run finished after 06:00 UTC | Tell finance; look at the slowest task in the run; check the extract arrived on time. |
| Need to reprocess history | Logic change or late corrected files | Trigger `exchange_backfill` with the nights, `full_refresh` and a `select`. |
| Customer asks to be forgotten | Right to erasure | `make erase CUSTOMER_ID=...` (logged; re-applied after every load). |
