# Schema change detection (Phase 6)

The application team changes the production database; the data team finds out when a report breaks. These two paths make sure the data team finds out first.

## Path 1: companies with Flyway

```bash
uv run python -m schema_watch.flyway_check [--fail-on-breaking]
```

Each night, after loading, the check reads the source's `flyway_schema_history` (from the latest extract), compares it with the versions it has already seen (`ops.flyway_seen`), and for every new migration:

1. parses the SQL (`schema_watch/migrations.py`) into the tables and columns it changes;
2. classifies each change: **breaking** (rename, drop, type change, `NOT NULL` without a default) or **additive** (new nullable column, new table);
3. walks dbt's own lineage graph from the matching source to every downstream model, test and exposure (dashboard, notebook, agent);
4. posts to Slack if `SLACK_WEBHOOK_URL` is set, always logs, and writes `ops.schema_change_alerts` (shown on the data health page).

It also alerts if an **already applied** migration's checksum changes: someone edited history.

The first run records a baseline. In the demo, night 2 brings V10 and V11:

```
:rotating_light: Source schema change (breaking): V10 V10__rename_withdrawal_send_address.sql:
  send_address renamed to destination_address
  - crypto_withdrawals.send_address: ... Downstream: 15 models (fct_withdrawals, fct_fees,
    fct_reviews, int_money_movements, ...), 34 tests,
    exposures: analytics_agent, churn_model_notebook, exchange_dashboard
  Action: review, then add an approved rename or contract change in loader/contracts.yml
:information_source: Source schema change (additive): V11 V11__add_profile_marketing_opt_in.sql:
  new column marketing_opt_in
```

## Path 2: companies without Flyway history

`.github/workflows/schema-change.yml` runs on any pull request that touches `source_db/migrations/`. It parses the changed files, maps them to dbt sources and lineage (`dbt parse` only, no warehouse needed) and comments on the pull request with a table of downstream models, tests and consumers, flagging breaking changes. The engineers changing the application database see what they would break before they merge.

```bash
uv run python -m schema_watch.pr_impact --files source_db/migrations/V10__rename_withdrawal_send_address.sql
```

## The third line of defence: contracts at load time

Even if both alerts are missed, the loader's schema contract (Phase 2) rejects a night whose files are missing a contracted column, unless an approved rename explains it. Breaking changes fail loudly; additive ones are loaded and logged. Inside dbt, staging reads renamed columns under both names and Tier 3 model contracts fail if a model's shape changes.

| Layer | Catches | When |
|---|---|---|
| PR comment | Breaking change before it is merged | Before release |
| Flyway check | Every new migration, with lineage, and edited history | The night it reaches the extract |
| Loader contract | Missing column without approval | Before any data loads |
| dbt contracts | A model's shape changed | At build time |
