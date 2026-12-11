# Raw loading (Phase 2)

The loader (`loader/`) lands each night's files in the `raw` schema of the warehouse. It is deliberately boring: it never transforms data, it only lands it safely and records what it did.

```bash
uv run python -m loader --batch batch_001     # one night
uv run python -m loader --all                 # every night, in order
```

## The rules every load follows

| Rule | How | Why |
|---|---|---|
| Land everything as text | `read_csv(..., all_varchar = true)` | A source that changes a type (an integer becomes a decimal) can never break a load. Types are applied once, in staging, where a bad value fails loudly in a model instead of silently in a loader. |
| Record load metadata on every row | `_batch_id`, `_source_file`, `_file_sha256`, `_row_number`, `_loaded_at`, `_load_id` | Any row can be traced to the exact file and load that brought it in. |
| Validate before loading | Each OLTP file must match its control file (`_batch.json`: row count and SHA-256) and its schema contract (`loader/contracts.yml`) | A partial or corrupted delivery is rejected before it reaches the warehouse. |
| All or nothing per extract | One transaction for every table in the night's OLTP extract | Tables in one extract must stay consistent with each other. A failed ledger file must not leave the trades table one night ahead. |
| Idempotent | A file already loaded with the same checksum is skipped; a re-delivered file with different content replaces the earlier delivery's rows | Re-running a night (a retry, a backfill) never duplicates data. |
| Log everything | `raw._load_log` (every attempt: loaded, skipped, reloaded, rejected), `raw._batches` (one row per extract), `raw._schema_changes` | The data health page and the runbook read these. |
| Re-apply erasures | After every load, `ops.erasure_log` is re-applied | A reloaded file can never bring an erased customer's data back. |

## Schema contracts

`loader/contracts.yml` lists the columns each OLTP table must have, and which of them the database declares `NOT NULL`.

- A contracted column that is **missing** is a breaking change. The whole night is rejected, and the load fails with the column name.
- A column that is **not in the contract** is additive. It is loaded (the raw table gains a text column) and logged.
- A **null in a required column** rejects the night too. The database would never have allowed it, so it means the extract is broken, not the data. Columns that the business requires but the database does not (a customer's residential country) are not checked here; staging flags them instead.
- An **approved rename** (`approved_renames`) is loaded and logged. Staging reads both names. Adding a rename to the contract is the human decision point, taken after reviewing the schema change alert (Phase 6).

In the demo, night 2 brings Flyway V10 (a rename, already approved in the contract) and V11 (a new column). Both are absorbed and logged. Remove the approved rename from the contract and night 2 is rejected: `tests/test_loader.py` proves it.

## What is tested

`tests/test_loader.py`: re-running never duplicates; every row has metadata; a truncated file rejects the whole batch and leaves no OLTP tables behind; a breaking change fails without an approved rename; the approved rename and the new column are logged; a re-delivered file replaces the earlier one; control-file row counts are enforced.

## In production

Files would land in object storage (S3, GCS) and load with `COPY INTO` from a stage on Snowflake, which records file-level load metadata itself. The rules above stay the same: control-file validation, a contract check, idempotency by file checksum, one transaction per extract. See the source playbook (Phase 12) for each source type.
